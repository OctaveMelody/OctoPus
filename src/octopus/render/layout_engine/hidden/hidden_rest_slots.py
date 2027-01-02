"""Hidden-rest slot compatibility reconciliation."""

from __future__ import annotations

from fractions import Fraction
from itertools import accumulate, pairwise
from typing import NamedTuple

from ....normalization.types import MusicEvent, MusicRowAddress, SystemModel, VoiceModel
from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ...core.layout_widths import REST_WIDTH
from ...core.roles import construct_ids_for_role
from ..beat_grid_engine.analysis import singleton_exact_beat_columns
from ..shared_measure.slicing import row_barline_indices
from ..streams import first_meter, meter_beat_duration, split_events_into_measures
from ..visibility import is_bz_placeholder_event as _is_bz_placeholder_event
from .hidden_rest_signatures import _HIDDEN_REST_ROW_SIGNATURES, event_shape
from .hidden_streams import event_duration_fraction, hidden_rest_placeholder_event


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
    cache: _SourceCache = {}
    for row in row_events.values():
        row.sort(key=lambda item: item.slot)
        start = len(before)
        # An opening bar counts toward the ordinal but cannot have a predecessor.
        for ordinal, index in enumerate(row_barline_indices(row), 1):
            index += len(before) - start
            if index and _needs_hidden_rest_before_barline(
                row, index, system, ordinal=ordinal, time_sig=time_sig, cache=cache
            ):
                item = row[index]
                rest = LayoutEvent(
                    hidden_rest_placeholder_event(item.event, -200000 - len(before)),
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


class _Measure(NamedTuple):
    events: _Events
    bar: MusicEvent | None
    protected: bool
    duration: Fraction
    timed: _Events
    durations: tuple[Fraction, ...]

    def single_attack(self) -> bool:
        return len(self.timed) == 1 and self.timed[0].kind in {
            MusicTokenKind.NOTE, MusicTokenKind.REST,
        }


_Measures = list[_Measure]
_SourceCache = dict[tuple[int, int], _Measures]


def _source_measures(voice: VoiceModel, source_line: int) -> _Measures:
    """Keep the open tail distinct from written bars, including block ownership on bars."""
    row = [e for e in voice.events if e.span.start.line == source_line]
    blocked = {i for c in voice.constructs if c.kind == "block" for i in c.event_indices}
    measures = []
    for part in split_events_into_measures(row):
        protected = any(e.kind == MusicTokenKind.HIDDEN_REST or e.index in blocked for e in part)
        bar = part.pop() if part[-1].kind == MusicTokenKind.BARLINE else None
        # Preserve zero-time marks for source ownership, but exclude them from rhythmic slots.
        lengths = tuple(map(event_duration_fraction, part))
        timed = tuple(e for e, d in zip(part, lengths, strict=True) if d > 0)
        slots = tuple(d for d in lengths if d > 0)
        total = sum(lengths, Fraction())
        measures.append(_Measure(tuple(part), bar, protected, total, timed, slots))
    return measures


def _response_pair(current: _Measure, sibling: _Measure) -> bool:
    """One voice divides beat two and holds, the other holds then divides beat three."""
    own, peer = current.timed, sibling.timed
    note, hold = MusicTokenKind.NOTE, MusicTokenKind.EXTENSION
    if tuple(e.kind for e in own) != (MusicTokenKind.REST, note, note, note, hold):
        return False
    if tuple(e.kind for e in peer) != (note, hold, note, note, note, note):
        return False
    a, b = current.durations, sibling.durations
    return (
        a[0] == sum(a[1:3]) == a[3] == a[4] == 1
        and sum(b[:2]) == 2 and sum(b[2:4]) == 1 and b[4] <= 1 and sum(b) != sum(a)
    )


def _needs_hidden_rest_before_barline(
    row: list[LayoutEvent], barline_index: int, system: SystemModel | None,
    *, ordinal: int, time_sig: str, cache: _SourceCache,
) -> bool:
    previous = row[barline_index - 1].event
    if previous.kind == MusicTokenKind.HIDDEN_REST or _is_bz_placeholder_event(previous):
        return False
    if system is not None and _needs_context_slot(system, row, barline_index, time_sig, cache):
        return True
    return _matches_fallback(row, ordinal)


def _needs_context_slot(
    system: SystemModel, row: list[LayoutEvent], barline_index: int, time_sig: str,
    cache: _SourceCache,
) -> bool:
    target = row[barline_index]
    if not 0 <= target.voice < len(system.voices):
        return False
    voice = system.voices[target.voice]
    line = target.event.span.start.line
    groups = [
        g.rows for g in system.voice_groups if g.is_multi_voice
        and any(a.voice == voice.voice and a.source_line == line for a in g.rows)
    ]
    if len(groups) != 1:
        return False
    rows = groups[0]
    # Source events are immutable across slot insertions. Never share across systems.
    voices = {v.voice: v for v in system.voices}

    def source(number: int, source_line: int) -> _Measures:
        key = number, source_line
        if key not in cache:
            cache[key] = _source_measures(voices[number], source_line)
        return cache[key]

    measures = source(voice.voice, line)
    sources = {a: source(a.voice, a.source_line) for a in rows if a.voice in voices}
    if len(sources) == len(rows) and _needs_pickup_phrase_slot(
        row, target, measures, sources, time_sig
    ):
        return True
    idx = next(
        (i for i, m in enumerate(measures) if m.bar and m.bar.index == target.event.index), None
    )
    if idx is None or target.event.index < 0:
        return False
    # Meter changes count even on rows that cannot supply a duration peer.
    measure_meter = _resolved_measure_meter([measures, *sources.values()], idx, time_sig)
    current = measures[idx]
    previous = tuple(m.duration for m in measures[:idx])
    prefix = row[:barline_index + 1]
    prefix_clear = not any(i.block is not None for i in prefix) and not any(
        m.protected for m in measures[:idx + 1]
    )
    siblings: dict[Fraction, list[_Measure]] = {}
    for address, other in sources.items():
        if address.voice == voice.voice or len(other) <= idx or not (bar := other[idx].bar):
            continue
        if tuple(m.duration for m in other[:idx]) != previous:
            continue
        sibling = other[idx]
        # Only the response can tolerate an authored hidden rest further back.
        if (
            len(rows) == 2 and idx > 0 and previous[-1] == 4 and address.source_line != line
            and target.event.code == bar.code == "|" and target.block is None
            and first_meter(_resolved_measure_meter([measures, other], idx, time_sig)) == (4, 4)
            and not any(m.protected for pair in (measures, other) for m in pair[idx - 1:idx + 1])
            and _response_pair(current, sibling)
        ):
            return True
        if prefix_clear and not any(m.protected for m in other[:idx + 1]):
            siblings.setdefault(sibling.duration, []).append(sibling)
    if not siblings:
        return False
    longest = max(siblings)
    peers = siblings[longest]
    # Earlier generated slots consume no time and allow repeated syncopation.
    if len(rows) == 2 and _syncopated_pair(current, peers[0], measure_meter):
        return True
    if any(i.event.kind == MusicTokenKind.HIDDEN_REST for i in prefix):
        return False
    if longest - current.duration != 1:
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
    if current.single_attack() and peer.single_attack():
        return False
    a, b = singleton_exact_beat_columns(current.events), singleton_exact_beat_columns(peer.events)
    return a is None or b is None or len(a) != len(b)


def _sounded(events: _Events) -> bool:
    return bool(events) and events[0].kind == MusicTokenKind.NOTE and all(
        event.kind in {MusicTokenKind.NOTE, MusicTokenKind.EXTENSION} for event in events
    )


def _rest_entry(measure: _Measure) -> bool:
    """An eighth rest and three attacks fill two beats. A slur joins the last pair."""
    events = measure.timed
    return (
        measure.durations[:4] == (Fraction(1, 2),) * 4 and events[0].kind == MusicTokenKind.REST
        and all(e.kind == MusicTokenKind.NOTE for e in events[1:4])
        and bool(construct_ids_for_role(events[2], "slur", "start")
                 & construct_ids_for_role(events[3], "slur", "end"))
    )


def _pickup_ending(middle: _Measure, end: _Measure, generated: bool) -> bool:
    """Only a repeated entry also pads the generated ending."""
    written, tail = middle.timed, end.timed
    if (not tail or not written or written[0].kind != MusicTokenKind.REST
            or not _sounded(written[1:])):
        return False
    if _rest_entry(middle):
        return (
            sum(middle.durations) in (Fraction(7, 2), 4) and _rest_entry(end)
            and tail[-1].kind == MusicTokenKind.NOTE and tail[-1].duration_dots == 1
            and end.durations[-1] == Fraction(3, 2)
        )
    # A slur crosses the written bar and closes together with a tie on the final eighth.
    return (
        not generated and middle.durations == (1, 1, 1, 1)
        and _sounded(tail) and end.durations[-1] == Fraction(1, 2)
        and bool(construct_ids_for_role(written[1], "slur", "start")
                 & construct_ids_for_role(tail[-1], "slur", "end"))
        and any(
            construct_ids_for_role(e, "tie", "start")
            & construct_ids_for_role(tail[-1], "tie", "end") for e in tail[:-1]
        )
    )


def _pickup_phrase(measures: _Measures) -> tuple[_Measure, _Measure, _Measure] | None:
    """Both rows need a complementary pickup and open tail around a written measure."""
    if len(measures) < 3 or any(m.protected for m in measures):
        return None
    start, middle, end = measures[-3:]
    if (
        end.bar or not start.bar or not middle.bar or not start.bar.code == middle.bar.code == "|"
        or start.duration != Fraction(1, 2) or start.duration + end.duration != 4
    ):
        return None
    return start, middle, end


def _needs_pickup_phrase_slot(
    row: list[LayoutEvent], target: LayoutEvent, measures: _Measures,
    sources: dict[MusicRowAddress, _Measures], time_sig: str,
) -> bool:
    if (
        row[-1].event.index >= 0 or row[-1].event.kind != MusicTokenKind.BARLINE
        or first_meter(time_sig) != (4, 4) or any(item.block is not None for item in row)
        or not (phrase := _pickup_phrase(measures))
    ):
        return False
    opening, written, ending = phrase
    generated = target is row[-1]
    bar = written.bar
    if (
        not generated and (not bar or target.event.index != bar.index)
        or len(opening.timed) != 1 or opening.timed[0].kind != MusicTokenKind.REST
        or not _pickup_ending(written, ending, generated)
    ):
        return False
    last = next((i.event for i in reversed(row) if event_duration_fraction(i.event) > 0), None)
    if last is None or last.index != ending.timed[-1].index:
        return False
    if any(m.bar and _inline_meter(m.bar.code) for source in sources.values() for m in source):
        return False
    preceding = [m.duration for m in measures[:-3]]
    return any(
        address.source_line != target.event.span.start.line
        and [m.duration for m in peer[:-3]] == preceding
        and (other := _pickup_phrase(peer)) is not None and other[1].duration == 4
        and _sounded(other[0].timed) and _sounded(other[2].timed)
        for address, peer in sources.items()
    )


def _syncopated_pair(current: _Measure, sibling: _Measure, meter: str) -> bool:
    """The other voice crosses beat one with a quarter between shorter attacks."""
    own, peer = current.timed, sibling.timed
    note, hold = MusicTokenKind.NOTE, MusicTokenKind.EXTENSION
    if not own or own[0].kind != note or len(peer) < 3 or peer[0].kind != note:
        return False
    a, b = current.durations, sibling.durations
    if b[:2] != (0.5, 1) or peer[2].kind != note:
        return False
    signature = first_meter(meter)
    if signature == (2, 4):
        return (
            a in {(1, 1), (1.5, 0.5)} and b[2:] == (0.5,)
            and peer[1].kind in {note, MusicTokenKind.REST}
        )
    # In common time the final beat must split against a held note.
    return (
        signature == (4, 4) and sum(a) == sum(b) == 4
        and a[:2] == (1, 1) and peer[1].kind == note and Fraction(2) in accumulate(b)
        and ((a[-2:] == (0.5, 0.5) and peer[-1].kind == hold)
             or (b[-2:] == (0.5, 0.5) and own[-1].kind == hold))
    )


def _held_notes_align_against_syncopated_opening(
    current: _Measure, sibling: _Measure, time_sig: str,
) -> bool:
    """Reserve an extra slot for a first-beat crossing with aligned closing holds."""
    own, peer = current.timed, sibling.timed
    a, b = current.durations, sibling.durations
    note, hold = MusicTokenKind.NOTE, MusicTokenKind.EXTENSION
    attacks = [j for j, e in enumerate(own) if e.kind == note]
    if len(attacks) != 2 or attacks[0] != 0 or attacks[1] < 2:
        return False
    close = attacks[1]
    # The sibling opens with one extra attack. Both closing notes must be held.
    if (len(own) <= close + 1 or len(peer) <= close + 2
            or any(e.kind != note for e in peer[:close + 2])
            or any(e.kind != hold for e in (*own[1:close], *own[close + 1:], *peer[close + 2:]))):
        return False
    # Written durations are in quarter-note units in both simple and compound meter.
    meter = first_meter(time_sig) if time_sig else (4, 4)
    if meter is None or min(meter) <= 0:
        return False
    measure_length = Fraction(4 * meter[0], meter[1])
    beat = meter_beat_duration(time_sig)
    ends = tuple(accumulate(b[:close + 1]))
    return (
        ends[-1] == sum(a[:close]) and a[close] == b[close + 1]
        and sum(a) == sum(b) == measure_length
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
            if measure_index < len(row_measure) and (bar := row_measure[measure_index].bar):
                meter = _inline_meter(bar.code or "") or meter
    return meter


def _opening_measure_has_spare_slot(
    current: _Measure, sibling: _Measure,
) -> bool:
    current_slots, sibling_slots = current.durations, sibling.durations
    if len(sibling_slots) > len(current_slots):
        return True
    # With a quarter-note sibling grid, subdividing the last shared beat can
    # make the slot counts equal while leaving a final sibling beat unoccupied.
    if len(sibling_slots) < 2 or any(duration != 1 for duration in sibling_slots):
        return False
    prefix = sibling_slots[:-2]
    return current_slots[: len(prefix)] == prefix and sum(current_slots[len(prefix) :]) == 1


def _has_terminal_held_prefix_and_slashed_sibling_tail(
    current: _Measure, peer: _Measure, preceding_durations: tuple[Fraction, ...],
) -> bool:
    timed = current.timed
    if (len(timed) < 3 or timed[0].kind != MusicTokenKind.NOTE
            or timed[-1].kind != MusicTokenKind.REST or current.durations[-1] != 1
            or any(e.kind != MusicTokenKind.EXTENSION for e in timed[1:-1])):
        return False
    if sum(preceding_durations, current.duration).denominator != 1:
        return False
    ignored = {MusicTokenKind.ANNOTATION, MusicTokenKind.DECORATION}
    prefix = [e for e in current.events if e.kind not in ignored]
    sibling = [e for e in peer.events if e.kind not in ignored]
    tail = sibling[len(prefix) :]
    return (
        bool(tail)
        and all(
            a.kind == b.kind and event_duration_fraction(a) == event_duration_fraction(b)
            for a, b in zip(prefix, sibling, strict=False)
        )
        and all(e.kind == MusicTokenKind.NOTE and e.duration_slashes != 0 for e in tail)
        and 0 < sum(map(event_duration_fraction, tail)) < 1
    )


def _matches_fallback(row: list[LayoutEvent], ordinal: int) -> bool:
    """Ignore generated padding only. Preserve written rests and generated barlines."""
    for bar, shape in _HIDDEN_REST_ROW_SIGNATURES:
        if bar != ordinal or len(row) < len(shape):
            continue
        events = [i.event for i in row
                  if i.event.index >= 0 or i.event.kind != MusicTokenKind.HIDDEN_REST]
        if len(events) == len(shape) and all(
            event_shape(e) == expected for e, expected in zip(events, shape, strict=True)
        ):
            return True
    return False


__all__ = ["reconcile_hidden_rest_slots"]

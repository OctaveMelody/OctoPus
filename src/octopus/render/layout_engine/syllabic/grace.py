"""Grace timing and additive reserve planning for syllabic rows."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from fractions import Fraction

from octopus.normalization.grace import GRACE_NOTE_WIDTH, grace_marker_width
from octopus.render.core.layout_types import LayoutEvent
from octopus.render.layout_engine.hidden.hidden_streams import (
    event_duration_fraction as _event_duration_fraction,
)
from octopus.render.layout_engine.lyrics.lyric_selection import (
    fixed_lyric_connector_positions as _fixed_lyric_connector_positions,
)

from ....parser.ast import MusicTokenKind
from ..rows.row_signatures import row_event_onsets
from ..shared_measure.slicing import row_barline_indices
from .models import (
    SyllabicGraceState,
    SyllabicProfileState,
    SyllabicRowRequest,
)
from .profile import local_spacing


def uses_hidden_rest_led_internal_zkh_reserve_release(
    row: Sequence[LayoutEvent],
    index: int,
) -> bool:
    """Identify the first-ending hidden-rest-led hook without its legacy reserve.

    A first-ending opener historically enabled the dotted-hook reserve for every
    internal ``zkh`` event.  The source topology represented by a zero-duration
    hidden-rest sentinel immediately followed by a one-slash tied hook does not
    retain that reserve; the hook's normal event width remains authoritative.
    """
    if index <= 0 or index >= len(row) - 1:
        return False
    opener = row[0].event
    predecessor = row[index - 1].event
    event = row[index].event
    return (
        opener.kind == MusicTokenKind.BARLINE
        and opener.code.startswith("|n[")
        and predecessor.kind == MusicTokenKind.HIDDEN_REST
        and predecessor.code == "8"
        and _event_duration_fraction(predecessor) == 0
        and event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and event.duration_slashes == 1
        and "zkh" in event.decorations
        and "~" in event.code
    )


def build_syllabic_grace_state(
    request: SyllabicRowRequest, profile_state: SyllabicProfileState,
) -> SyllabicGraceState | None:
    """Reserve natural row space, then schedule fixed grace widths at exact onsets."""
    row = request.row
    events = [item.event for item in row]
    first, penultimate, last = events[0], events[-2], events[-1]
    width = profile_state.intrinsic_width
    tail_grid = profile_state.uses_leading_hook_dsb_tail_grid
    opens = "zkh" in first.decorations
    lyricless = not any(map(any, request.lyric_text_by_event.values()))
    note, dash, bar = MusicTokenKind.NOTE, MusicTokenKind.EXTENSION, MusicTokenKind.BARLINE
    pitched = {note, MusicTokenKind.RHYTHM_NOTE}
    if profile_state.uses_compound_half_beat_spanning_hook or (
        opens and len(row) >= 6 and len(row) % 3 == 0
        and all(e.kind == (note, dash, bar)[i % 3] for i, e in enumerate(events))
    ):
        width += 9.0
    if opens and first.duration_slashes == 2 and first.octave > 1:
        width += 9.0 if any("ykh" in e.code for e in events[1:]) else 18.0
    accidental = 0.0
    if (
        first.accidental is not None and "(" not in first.code and first.duration_slashes == 1
        and len(row) >= 4 and [e.kind for e in events[-3:]] == [dash, dash, bar]
    ):
        accidental = 7.2
        subdivided = local_spacing(request) and events[1].duration_slashes > 1
        width += accidental / 2.0 if subdivided else accidental + 9.0
    if tail_grid:
        width += 9.0
    if (
        opens and lyricless and "ykh" in penultimate.decorations
        and first.kind in pitched and events[1].kind == bar and last.code == "|w"
    ):
        width += 9.0
    if opens and first.duration_dots and any("ykh" in e.decorations for e in events[1:-2]):
        width += 9.0

    # A tied hidden closer can share a reserve with a dotted hook at the same index.
    hooks = {
        i for i, e in enumerate(events[1:-1], 1)
        if "zkh" in e.decorations and (e.duration_dots or first.code.startswith("|n["))
        and not uses_hidden_rest_led_internal_zkh_reserve_release(row, i)
    }
    hidden = [
        i for i, e in enumerate(events[1:-1], 1)
        if e.kind == MusicTokenKind.HIDDEN_REST and "ykh" in e.decorations
    ]
    if (
        last.code == "|y]" and hidden
        and any(e.duration_dots and "~" in e.code for e in events[:hidden[0]])
        and any(e.kind in pitched for e in events[hidden[-1] + 1:-1])
    ):
        hooks.add(hidden[0])
    width += 9.0 * len(hooks)
    anchors: set[int] = set()
    if (last.code == "|j" or tail_grid) and (
        penultimate.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
        or tail_grid and penultimate.kind == dash
    ):
        anchors = {
            i + 1 for i, e in enumerate(events[:-1]) if "&dsb_a" in e.code and "&bz" not in e.code
        }
    width += 14.4 * len(anchors)
    reservations = {i: grace_marker_width(raw) for i, raw in request.grace_raw_by_host.items()}
    if lyricless and GRACE_NOTE_WIDTH in reservations.values():
        width += 9.0
    if first.index in request.grace_host_indices and first.duration_dots:
        width -= 9.0
    if width <= 0:
        return None
    raw_graces = {
        i: request.grace_raw_by_host.get(item.event.index, "")
        for i, item in enumerate(row[:-1])
        if item.event.index in request.grace_host_indices
    }
    widths = {i: float(reservations.get(events[i].index, 0)) for i in raw_graces}
    verse_count = max(map(len, profile_state.lyrics), default=0)
    stops = _grace_replacements(row, raw_graces, verse_count)
    if widths and profile_state.uses_compound_meter:
        onsets = row_event_onsets(row)
        beat = Fraction(3, 2)
        for i in widths:
            if "~" in events[i].code:
                stop = bisect_left(onsets, (onsets[i] // beat + 1) * beat)
                stops[i] = min(stops.get(i, len(row)), stop)

    released = [0.0] * (len(row) + 1)
    for i, stop in stops.items():
        released[stop] += widths[i]
    active: list[float] = []
    total = 0.0
    for i in range(len(row)):
        total += widths.get(i, 0.0) - released[i]
        active.append(total)
    connectors = _fixed_lyric_connector_positions(row, request.lyric_text_by_event)
    if profile_state.uses_compound_meter and len(row) - 2 in connectors:
        if len(connectors) == 1 and not profile_state.compound_tied_dotted_closers:
            width += 9.0
        else:
            connectors = frozenset()
    return SyllabicGraceState(
        intrinsic_width=width,
        leading_accidental_reserve=accidental,
        dotted_hook_positions=frozenset(hooks),
        dsb_anchor_positions=frozenset(anchors),
        fixed_lyric_connector_positions=connectors,
        active_widths=tuple(active),
        fixed_width=sum(widths.values()),
    )


def _grace_replacements(
    row: list[LayoutEvent], raw_graces: dict[int, str], verse_count: int
) -> dict[int, int]:
    """Match repeated graces within measures, then apply generated-tail and row-head rules."""
    if not raw_graces:
        return {}
    bars = row_barline_indices(row)

    def next_bar(position: int) -> int | None:
        index = bisect_right(bars, position)
        return bars[index] if index < len(bars) else None

    replacements: dict[int, int] = {}
    by_measure: dict[int, list[int]] = {}
    latest: dict[tuple[int, str], int] = {}
    for pos, raw in raw_graces.items():
        measure = bisect_left(bars, pos)
        by_measure.setdefault(measure, []).append(pos)
        previous = latest.get((measure, raw))
        if previous is not None:
            end = next_bar(pos) if row[pos].event.duration_slashes else None
            replacements[previous] = pos if end is None else end
        latest[measure, raw] = pos

    first_measure = min(by_measure)
    for measure, positions in by_measure.items():
        start = bars[measure - 1] + 1 if measure else 0
        generated = (
            row[-1].event.code == "|w"
            and verse_count >= 2
            and (len(positions) >= 2 or measure == first_measure and positions[0] - start >= 3)
        )
        if len(positions) >= 3 or generated:
            closing = next_bar(positions[-1])
            if closing is not None:
                replacements.setdefault(positions[0], closing)

    if 0 in raw_graces:
        first = row[0].event
        if first.duration_dots:
            replacements.clear()
        if first.duration_dots or first.duration_slashes:
            first_bar = next_bar(0)
            if first_bar is not None:
                replacements.setdefault(0, first_bar)
    return replacements


__all__ = [
    "build_syllabic_grace_state",
    "uses_hidden_rest_led_internal_zkh_reserve_release",
]

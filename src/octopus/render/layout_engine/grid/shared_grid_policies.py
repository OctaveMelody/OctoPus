"""Pure shared-row grid admission policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from itertools import zip_longest

from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent
from octopus.render.layout_engine.hidden.hidden_streams import event_duration_fraction
from octopus.render.layout_engine.rows.row_signatures import (
    row_lyric_profiles,
    shared_measure_durations_match,
)
from octopus.render.layout_engine.visibility import is_synthetic_hidden_rest_placeholder

from ..signatures import measure_durations
from .beat_grid import TIMED_KINDS, BeatShape, four_voice_majority_beat_shape
from .grid_policies import aligned_bars, split_measures

Rows = Sequence[Sequence[LayoutEvent]]
VoiceLyrics = Mapping[int, Mapping[tuple[int, int], Sequence[str]]]
_PITCHED = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}


def uses_four_beat_refinement_grid(rows: Rows) -> bool:
    """Look for six- and four-event versions of the same four beats."""
    for measures in zip_longest(*(split_measures(row) for row in rows), fillvalue=[]):
        fine = coarse = False
        for measure in measures:
            events = [i.event for i in measure if i.event.kind != MusicTokenKind.BARLINE]
            if len(events) == 4:
                coarse |= all(event_duration_fraction(e) == 1 for e in events)
            if len(events) == 6 and all(
                e.kind in {MusicTokenKind.NOTE, MusicTokenKind.EXTENSION} for e in events
            ):
                fine |= sum(map(event_duration_fraction, events)) == 4
        if fine and coarse:
            return True
    return False


def singing_rows(rows: Rows, lyrics: VoiceLyrics, *, row_only: bool = False) -> tuple[bool, ...]:
    """Grid ownership uses the entire voice. Visible lyrics use only hosts in this row."""
    def sings(row: Sequence[LayoutEvent]) -> bool:
        texts = lyrics.get(row[0].voice, {})
        return any(map(any, row_lyric_profiles(row, texts) if row_only else texts.values()))

    return tuple(map(sings, rows))


def majority_partition(rows: Rows, lyrics: VoiceLyrics) -> BeatShape | None:
    """One singing row and a lossless 3:1 partition. Preserve source order."""
    if len(rows) != 4 or not all(rows) or sum(singing_rows(rows, lyrics)) != 1:
        return None
    return four_voice_majority_beat_shape([[i.event for i in row] for row in rows])


def _swap_deltas(
    rows: Rows, lyrics: Sequence[bool], *, measures: int, extra: int,
    terminal_gap: Fraction | None = None, target: tuple[int | Fraction, ...] = (),
) -> tuple[int, ...]:
    """Check shared measure timing and return signed timed-event count differences."""
    if (
        len(rows) != 2 or tuple(lyrics) != (True, terminal_gap is not None)
        or any(not row or row[-1].event.kind != MusicTokenKind.BARLINE for row in rows)
        or rows[0][0].voice == rows[1][0].voice or abs(len(rows[0]) - len(rows[1])) != extra
        or any(i.block is not None for row in rows for i in row)
    ):
        return ()
    a, b = map(measure_durations, rows)
    if len(a) != measures or len(b) != measures or (target and a != target):
        return ()
    if a[:-1] != b[:-1] or abs(a[-1] - b[-1]) != (terminal_gap or 0):
        return ()

    def counts(row: Sequence[LayoutEvent]) -> list[int]:
        return [sum(i.event.kind in TIMED_KINDS for i in m) for m in split_measures(row)]

    return tuple(x - y for x, y in zip(*map(counts, rows), strict=True))


def uses_two_voice_terminal_duration_swap_grid(
    rows: Rows, visible_lyric_rows: Sequence[bool]
) -> bool:
    """Two singing voices exchange one event and end half a beat apart."""
    delta = _swap_deltas(
        rows, visible_lyric_rows, measures=4, extra=0, terminal_gap=Fraction(1, 2)
    )
    return delta[:2] == (0, 0) and sorted(delta[2:]) == [-1, 1]


def uses_two_voice_single_lyric_event_swap_grid(
    rows: Rows, visible_lyric_rows: Sequence[bool]
) -> bool:
    """One extra event in one measure with no change in duration."""
    delta = _swap_deltas(rows, visible_lyric_rows, measures=6, extra=1)
    return sum(map(abs, delta)) == 1


def uses_two_voice_four_measure_compound_event_swap_grid(
    rows: Rows, visible_lyric_rows: Sequence[bool]
) -> bool:
    """Keep the sparse row's barline and the primary row's compound reserves."""
    delta = _swap_deltas(
        rows, visible_lyric_rows, measures=4, extra=2, target=(3, Fraction(9, 2)) * 2
    )
    return sorted(map(abs, delta)) == [0, 0, 0, 2] and not any(
        i.event.kind == MusicTokenKind.HIDDEN_REST for row in rows for i in row
    )


def synthetic_hidden_rest_pre_barline_release_index(
    row: Sequence[LayoutEvent],
) -> int | None:
    """Return the index of a released alignment placeholder, if present."""
    for index, item in enumerate(row[1:-1], 1):
        previous = row[index - 1].event
        if (is_synthetic_hidden_rest_placeholder(item.event) and item.block is None
                and previous.kind in _PITCHED and previous.duration_slashes == 1
                and row[index + 1].event.kind == MusicTokenKind.BARLINE):
            return index
    return None


def uses_lyric_unequal_slot_duration_grid(rows: Rows, visible_lyric_rows: Sequence[bool]) -> bool:
    if len(rows) != 2 or tuple(visible_lyric_rows) != (True, True):
        return False
    first, second = (row[0].event for row in rows)
    left, right = (row[-2].event for row in rows)
    rest = MusicTokenKind.REST
    if right.kind in _PITCHED and ")" in right.code and right.duration_slashes == 2:
        return (
            first.code == second.code
            or (first.kind in {rest, MusicTokenKind.HIDDEN_REST} and second.kind in _PITCHED)
            or all(e.kind in _PITCHED and "(" in e.code for e in (first, second))
        )
    if all(e.kind == rest and e.code == "0" for e in (first, second)):
        return (left.kind == rest) != (right.kind == rest)
    return (first.kind in _PITCHED and "(" in first.code
            and second.kind == right.kind == rest and left.kind in _PITCHED)


def uses_single_lyric_unequal_slot_duration_grid(
    rows: Rows, visible_lyric_rows: Sequence[bool]
) -> bool:
    if (len(rows) != 2 or tuple(visible_lyric_rows) != (True, False)
            or len(rows[0]) == len(rows[1]) or not shared_measure_durations_match(rows)
            or any(len(row) < 2 or row[-1].event.kind != MusicTokenKind.BARLINE for row in rows)):
        return False
    starts = [row[0].event for row in rows]
    ends = [row[-2].event for row in rows]
    if all(e.kind in _PITCHED and e.duration_slashes == 1 for e in starts) and all(
        e.kind in {MusicTokenKind.REST, MusicTokenKind.EXTENSION} and e.code == "-" for e in ends
    ):
        return True
    return starts[0].code == starts[1].code and all(
        e.kind in _PITCHED and "." in e.code and ")" in e.code for e in ends
    )


def uses_single_lyric_compound_grid(rows: Rows, visible_lyric_rows: Sequence[bool]) -> bool:
    return (len(rows) == 2 and tuple(visible_lyric_rows) == (True, False)
            and len(aligned_bars(rows)) >= 2)


__all__ = [
    *[name for name in globals() if name.startswith("uses_")],
    "majority_partition",
    "singing_rows",
    "synthetic_hidden_rest_pre_barline_release_index",
]

"""Pure shared-row grid admission policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from itertools import zip_longest
from typing import Literal

from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent
from octopus.render.layout_engine.hidden.hidden_streams import event_duration_fraction
from octopus.render.layout_engine.rows.row_signatures import row_lyric_hosts
from octopus.render.layout_engine.visibility import is_synthetic_hidden_rest_placeholder

from ..signatures import measure_durations
from ..streams import full_measure_beats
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
        return any(map(any, row_lyric_hosts(row, texts) if row_only else texts.values()))

    return tuple(map(sings, rows))


def majority_partition(rows: Rows, lyrics: VoiceLyrics) -> BeatShape | None:
    """One singing row and a lossless 3:1 partition. Preserve source order."""
    if len(rows) != 4 or not all(rows) or sum(singing_rows(rows, lyrics)) != 1:
        return None
    return four_voice_majority_beat_shape([[i.event for i in row] for row in rows])


GRID_KINDS = TIMED_KINDS | {
    MusicTokenKind.BARLINE, MusicTokenKind.SPAN_START, MusicTokenKind.SPAN_END,
    MusicTokenKind.ANNOTATION, MusicTokenKind.GRACE_GROUP,
}


class GridTiming:
    """Completed measures of the selected rows, before any projection or lyric substitution."""

    def __init__(self, rows: Sequence[list[LayoutEvent]]) -> None:
        self.rows = tuple(rows)
        self.durations = tuple(map(measure_durations, rows))
        self.match = len(set(self.durations)) == 1

    def eligible(self, *, left: float, time_sig: str) -> bool:
        """A BZ tail is a real bar. DSB placeholders need their own shadow grid."""
        rows = self.rows
        if len(rows) < 2 or len({r[0].voice for r in rows if r}) != len(rows):
            return False
        if len(set(map(len, self.durations))) != 1 or len(self.durations[0]) < 2:
            return False
        for row in rows:
            if row[0].x not in (left, left + row[0].event.grace_reservation):
                return False
            if any(i.event.kind not in GRID_KINDS or i.block not in (None, "bz-tail") for i in row):
                return False
        if len(rows) >= 4:
            return True
        full = full_measure_beats(time_sig)
        opening = {d[0] for d in self.durations}
        return full is not None and (opening == {full} or (
            len(rows) == 3 and len(opening) == 1 and 0 < min(opening) < full
        ))

    def swap(self, singing: Sequence[bool]) -> Literal["single", "compound", "terminal"] | None:
        """Classify exchanges by signed timed-event counts, preserving voice order."""
        rows = self.rows
        if (len(rows) != 2 or tuple(singing) not in ((True, False), (True, True))
                or any(not r or r[-1].event.kind != MusicTokenKind.BARLINE for r in rows)
                or rows[0][0].voice == rows[1][0].voice):
            return None
        a, b = self.durations
        extra = abs(len(rows[0]) - len(rows[1]))
        if singing[1]:
            if (extra or len(a) != 4 or len(b) != 4 or a[:-1] != b[:-1]
                    or abs(a[-1] - b[-1]) != Fraction(1, 2)):
                return None
        elif not self.match or not (
            extra == 1 and len(a) == 6 or extra == 2 and a == (3, Fraction(9, 2)) * 2
        ):
            return None
        if any(i.block is not None for row in rows for i in row):
            return None

        def counts(row: Sequence[LayoutEvent]) -> list[int]:
            return [sum(i.event.kind in TIMED_KINDS for i in m) for m in split_measures(row)]

        delta = [x - y for x, y in zip(*map(counts, rows), strict=True)]
        if singing[1]:
            return "terminal" if delta[:2] == [0, 0] and sorted(delta[2:]) == [-1, 1] else None
        # A single voice owns all extra timed events in exactly one measure.
        if [abs(d) for d in delta if d] != [extra]:
            return None
        if extra == 1:
            return "single"
        return None if self.has_hidden_rest() else "compound"

    def has_hidden_rest(self) -> bool:
        return any(i.event.kind == MusicTokenKind.HIDDEN_REST for row in self.rows for i in row)

    def direct(self, left: float, time_sig: str, lyrics: VoiceLyrics) -> bool:
        if not self.eligible(left=left, time_sig=time_sig):
            return False
        if len(self.rows) >= 4 or (self.match and not self.has_hidden_rest()):
            return True
        if len(self.rows) != 2:
            return False
        singing = singing_rows(self.rows, lyrics)
        return (uses_lyric_unequal_slot_duration_grid(self.rows, singing)
                or self.swap(singing) in ("single", "terminal"))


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
    grid: GridTiming, visible_lyric_rows: Sequence[bool]
) -> bool:
    rows = grid.rows
    if (len(rows) != 2 or tuple(visible_lyric_rows) != (True, False)
            or len(rows[0]) == len(rows[1]) or not grid.match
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
    "GRID_KINDS",
    "GridTiming",
    "majority_partition",
    "singing_rows",
    "synthetic_hidden_rest_pre_barline_release_index",
]

"""Typed reserve policy for the temporary-meter dotted row family."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..keys import SourceEventKey, source_event_key
from ..rows.row_signatures import row_lyric_profiles
from ..shared_measure.slicing import row_barline_indices, timed_intervals
from ..signatures import measure_durations
from ..streams import first_meter
from .dotted_reserves import has_tie_role, leading_dotted_tie, single_source_line


def dotted_temporary_meter_reserve(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
    *,
    time_sig: str,
) -> tuple[SourceEventKey, ...] | None:
    """Identify candidates for the measured 4/4 to 2/4 and back reserve."""

    bars = row_barline_indices(row)
    if (
        first_meter(time_sig) != (4, 4)
        or not single_source_line(row)
        or measure_durations(row) != (4, 2, 4, 4)
        or row[-1].event.code != "|"
        or sum(i.event.code.count("'p:") for i in row) != 2
        or row[bars[0]].event.code != "|'p:2/4'"
        or row[bars[1]].event.code != "|z'p:4/4'"
    ):
        return None

    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if not any(map(any, lyric_profiles)) or any(len(p) > 2 for p in lyric_profiles):
        return None
    closer, restored_note = row[bars[0] + 1], row[bars[2] - 1]
    opener = row[bars[2] + 1].event
    if not (
        opener.kind == MusicTokenKind.NOTE
        and opener.duration_dots == opener.duration_slashes == 1
        and event_duration_fraction(opener) == Fraction(3, 4)
        and closer.event.kind == MusicTokenKind.NOTE
        and event_duration_fraction(closer.event) == 1
        and "ykh" in closer.event.code
        and has_tie_role(closer, "end")
        and restored_note.event.kind == MusicTokenKind.NOTE
        and event_duration_fraction(restored_note.event) == Fraction(1, 4)
        and restored_note.event.duration_slashes == 2
        and restored_note.event.duration_dots == 0
    ):
        return None

    return tuple(source_event_key(i) for i in (row[bars[1]], closer, restored_note))


def restored_meter_borrowed_cursor_indices(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> frozenset[int]:
    """After the tied pickup and single 2/4 excursion, borrow at most three restored beats."""
    # Shorter rows lack reference evidence for the borrowed cursor.
    if len(row) <= 34 or not leading_dotted_tie(row, time_sig):
        return frozenset()
    temporary = tuple(index for index, item in enumerate(row) if "'p:2/4'" in item.event.code)
    restored = tuple(index for index, item in enumerate(row) if "'p:4/4'" in item.event.code)
    if len(temporary) != 1 or len(restored) != 1 or temporary[0] >= restored[0]:
        return frozenset()
    stop = next((i for i in row_barline_indices(row) if i > restored[0]), len(row))
    intervals = timed_intervals(row, slice(restored[0] + 1, stop)) if stop > restored[0] + 1 else ()
    return frozenset(i for start, _, i in intervals if start < 3)


__all__ = [
    "dotted_temporary_meter_reserve",
    "restored_meter_borrowed_cursor_indices",
]

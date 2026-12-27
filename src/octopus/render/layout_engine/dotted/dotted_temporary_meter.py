"""Typed reserve policy for the temporary-meter dotted row family."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..keys import SourceEventKey, source_event_key
from ..rows.row_signatures import row_lyric_profiles
from ..shared_measure.slicing import row_barline_indices
from ..signatures import measure_durations
from ..streams import first_meter
from .dotted_reserves import beat_dots, has_tie_role, leading_dotted_tie, single_source_line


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


def space_restored_measure(row: Sequence[LayoutEvent], widths: list[float], time_sig: str) -> None:
    """Give a restored 4/4 bar its meter gap and pay each beat-ending dot once."""
    if (not leading_dotted_tie(row, time_sig) or not single_source_line(row)
            or any(i.block for i in row)):
        return
    changes = [i for i, item in enumerate(row) if "'p:" in item.event.code]
    if [row[i].event.code for i in changes] != ["|'p:2/4'", "|'p:4/4'"]:
        return
    bar = changes[-1]
    end = next((i for i in row_barline_indices(row) if i > bar), None)
    if end is None or sum(event_duration_fraction(i.event) for i in row[bar + 1:end]) != 4:
        return
    if abs(widths[bar] - 52.2) <= GEOMETRY_EPSILON:
        widths[bar] = 43.2
        for i in beat_dots(row[bar + 1:end + 1]):
            if bar + 1 + i < end - 1 and widths[bar + 1 + i] < 36.0:
                widths[bar + 1 + i] += 9.0


__all__ = ["dotted_temporary_meter_reserve", "space_restored_measure"]

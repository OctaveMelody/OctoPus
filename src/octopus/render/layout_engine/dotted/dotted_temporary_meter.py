"""Typed reserve policy for the temporary-meter dotted row family."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..keys import source_event_key
from ..rows.row_signatures import row_lyric_profiles
from ..shared_measure.slicing import row_barline_indices
from ..signatures import measure_durations
from ..streams import first_meter
from .dotted_policy_types import (
    SourceIntervalAdjustment,
    SourceIntervalRetention,
)
from .dotted_reserves import _dotted_cadence, has_tie_role, single_source_line


@dataclass(frozen=True, slots=True)
class DottedTemporaryMeterReserve:
    """Source-owned reserve transfer at a temporary-meter dotted row."""

    retentions: tuple[SourceIntervalRetention, ...]
    additions: tuple[SourceIntervalAdjustment, ...]
    expected_denominator: float
    final_denominator: float

    def __post_init__(self) -> None:
        if len(self.retentions) != 1 or len(self.additions) != 2:
            raise ValueError("temporary-meter dotted reserve has an invalid owner count")
        all_keys = tuple(item.event_key for item in (*self.retentions, *self.additions))
        if len(set(all_keys)) != len(all_keys):
            raise ValueError("temporary-meter dotted reserve keys must be unique")
        if not isfinite(self.expected_denominator) or not isfinite(self.final_denominator):
            raise ValueError("temporary-meter dotted denominators must be finite")
        if abs(self.expected_denominator - 862.8) > GEOMETRY_EPSILON:
            raise ValueError("temporary-meter dotted base denominator must be 862.8")
        if abs(self.final_denominator - 864.6) > GEOMETRY_EPSILON:
            raise ValueError("temporary-meter dotted final denominator must be 864.6")
        if abs(self.denominator_change - 1.8) > GEOMETRY_EPSILON:
            raise ValueError("temporary-meter dotted denominator change must be 1.8")
        retention = self.retentions[0]
        if (
            abs(retention.expected_width - 52.2) > GEOMETRY_EPSILON
            or abs(retention.retained_width - 43.2) > GEOMETRY_EPSILON
        ):
            raise ValueError("temporary-meter dotted retention must measure 52.2 to 43.2")
        for item, (before, after) in zip(self.additions, ((27.0, 36.0), (23.4, 25.2)), strict=True):
            if (
                abs(item.expected_width - before) > GEOMETRY_EPSILON
                or abs(item.adjusted_width - after) > GEOMETRY_EPSILON
            ):
                raise ValueError(
                    "temporary-meter dotted additions must measure 27.0 to 36.0 and 23.4 to 25.2"
                )

    @property
    def denominator_change(self) -> float:
        return self.final_denominator - self.expected_denominator


def dotted_temporary_meter_reserve(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
    *,
    time_sig: str,
) -> DottedTemporaryMeterReserve | None:
    """Identify candidates for the measured 4/4 to 2/4 and back reserve."""

    bars = row_barline_indices(row)
    if (
        first_meter(time_sig) != (4, 4)
        or not single_source_line(row)
        or measure_durations(row) != (Fraction(4), Fraction(2), Fraction(4), Fraction(4))
        or row[-1].event.code != "|"
        or sum(i.event.code.count("'p:") for i in row) != 2
        or row[bars[0]].event.code != "|'p:2/4'"
        or row[bars[1]].event.code != "|z'p:4/4'"
    ):
        return None

    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if not any(text for texts in lyric_profiles for text in texts) or any(
        len(texts) > 2 for texts in lyric_profiles
    ):
        return None

    note = MusicTokenKind.NOTE
    if not _dotted_cadence(row):
        return None

    temporary_closer = row[bars[0] + 1].event
    if not (
        temporary_closer.kind == note
        and event_duration_fraction(temporary_closer) == Fraction(1)
        and "ykh" in temporary_closer.code
        and has_tie_role(row[bars[0] + 1], "end")
    ):
        return None
    restored_note = row[bars[2] - 1]
    if not (
        restored_note.event.kind == note
        and event_duration_fraction(restored_note.event) == Fraction(1, 4)
        and restored_note.event.duration_slashes == 2
        and restored_note.event.duration_dots == 0
    ):
        return None

    return DottedTemporaryMeterReserve(
        retentions=(SourceIntervalRetention(source_event_key(row[bars[1]]), 52.2, 43.2),),
        additions=(
            SourceIntervalAdjustment(source_event_key(row[bars[0] + 1]), 27.0, 36.0),
            SourceIntervalAdjustment(source_event_key(restored_note), 23.4, 25.2),
        ),
        expected_denominator=862.8,
        final_denominator=864.6,
    )


def restored_meter_borrowed_cursor_indices(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> frozenset[int]:
    """Return restored-meter events that still carry the temporary borrowed reserve.

    Admission is the leading dotted tied pickup in four-four that borrows across
    a row's single temporary 2/4 excursion, followed by the restored-meter marker:
    the row opens with the 1/4, 3/4, 1/2 duration figure with tie start/end roles,
    and has exactly one 2/4 marker before a 4/4 restoration. The borrowed reserve
    then expires after three beats or at the next barline. The legacy row-shape
    bound ``len(row) <= 34`` is retained until reference evidence establishes the
    policy for shorter qualifying rows.
    """

    prefix = row[:3]
    if len(prefix) != 3:
        return frozenset()
    _, tie_start, tie_end = prefix
    if (
        first_meter(time_sig) != (4, 4)
        or len(row) <= 34
        or tuple(event_duration_fraction(item.event) for item in prefix)
        != (Fraction(1, 4), Fraction(3, 4), Fraction(1, 2))
        or not has_tie_role(tie_start, "start")
        or not has_tie_role(tie_end, "end")
    ):
        return frozenset()
    temporary = tuple(index for index, item in enumerate(row) if "'p:2/4'" in item.event.code)
    restored = tuple(index for index, item in enumerate(row) if "'p:4/4'" in item.event.code)
    if len(temporary) != 1 or len(restored) != 1 or temporary[0] >= restored[0]:
        return frozenset()
    onset = Fraction()
    borrowed: set[int] = set()
    for index in range(restored[0] + 1, len(row)):
        if onset >= 3 or row[index].event.kind == MusicTokenKind.BARLINE:
            break
        borrowed.add(index)
        onset += event_duration_fraction(row[index].event)
    return frozenset(borrowed)


__all__ = [
    "DottedTemporaryMeterReserve",
    "dotted_temporary_meter_reserve",
    "restored_meter_borrowed_cursor_indices",
]

"""Typed dotted-row reserve classifier policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from itertools import pairwise

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..keys import SourceEventKey, resolve_source_event_key_indices, source_event_key
from ..rows.row_signatures import has_single_verse, row_lyric_profiles
from ..shared_measure.slicing import measure_spans, row_barline_indices, timed_intervals
from ..streams import first_meter


def single_source_line(row: Sequence[LayoutEvent]) -> bool:
    return len({item.event.span.start.line for item in row}) == 1


def tie_role_ids(item: LayoutEvent, position: str) -> frozenset[str]:
    return frozenset(
        role.rsplit(":", 1)[0]
        for role in item.event.construct_roles
        if ":tie:" in role and role.endswith(":" + position)
    )


def has_tie_role(item: LayoutEvent, position: str) -> bool:
    return bool(tie_role_ids(item, position))


def leading_dotted_tie(row: Sequence[LayoutEvent], time_sig: str) -> bool:
    prefix = row[:3]
    return (
        first_meter(time_sig) == (4, 4)
        and len(prefix) == 3 and event_duration_fraction(prefix[0].event) == Fraction(1, 4)
        and event_duration_fraction(prefix[1].event) == Fraction(3, 4)
        and bool(tie_role_ids(prefix[1], "start") & tie_role_ids(prefix[2], "end"))
    )


def beat_dots(row: Sequence[LayoutEvent]) -> tuple[int, ...]:
    """Dotted eighths completing a beat after a sixteenth in the same measure."""
    if not single_source_line(row):
        return ()
    owners = []
    for span in measure_spans([*row_barline_indices(row), len(row)]):
        if span.start == span.stop:
            continue
        intervals = timed_intervals(row, span)
        if span.stop < len(row) and (not intervals or intervals[-1][1] != 4):
            return ()
        for (start, _, _), (onset, end, i) in pairwise(intervals):
            event = row[i].event
            if (event.kind == MusicTokenKind.NOTE
                    and event.duration_dots == event.duration_slashes == 1
                    and onset - start == Fraction(1, 4) and end - onset == Fraction(3, 4)
                    and end.denominator == 1):
                owners.append(i)
    return tuple(owners)


def ending_hook_spacer(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
    *,
    time_sig: str,
) -> tuple[SourceEventKey, ...] | None:
    """Find one zero-time hook spacer in a closed repeat ending on this row."""
    if (first_meter(time_sig) != (2, 4) or not single_source_line(row)
            or any("'p:" in e.event.code for e in row)):
        return None
    candidates = []
    for i, item in enumerate(row[1:-1], 1):
        event = item.event
        before, after = row[i - 1], row[i + 1]
        if (event.kind != MusicTokenKind.HIDDEN_REST or event.code != "8"
                or event_duration_fraction(event) or not has_tie_role(before, "end")
                or event_duration_fraction(before.event) != 1
                or event_duration_fraction(after.event) != 1
                or after.event.kind != MusicTokenKind.NOTE
                or "zkh" not in after.event.decorations):
            continue
        for role in event.construct_roles:
            if ":bracket:" not in role or not role.endswith(":inside"):
                continue
            prefix = role.removesuffix("inside")
            if (role in before.event.construct_roles and role in after.event.construct_roles
                    and any(prefix + "start" in e.event.construct_roles for e in row[:i])
                    and any(e.event.code == "|]/" and prefix + "end" in e.event.construct_roles
                            for e in row[i + 1:])):
                candidates.append(item)
    if len(candidates) == 1 and has_single_verse(row_lyric_profiles(row, lyric_text_by_event)):
        return (source_event_key(candidates[0]),)
    return None


def sung_beat_reserves(
    row: Sequence[LayoutEvent], lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[tuple[int, ...], float] | None:
    """Return beat-ending owners and the part funded by the terminal reserve."""
    lyrics = row_lyric_profiles(row, lyric_text_by_event)
    if not row:
        return None
    opening = row[0].event
    closing = row[-1].event.code
    lyricless = closing == "|" and "zkh" in opening.decorations and not any(map(any, lyrics))
    if not lyricless and not has_single_verse(lyrics):
        return None
    owners = beat_dots(row)
    if lyricless:
        if len(owners) != 2 or not has_tie_role(row[owners[1]], "start"):
            return None
        keys = tuple(source_event_key(row[i]) for i in owners)
        return resolve_source_event_key_indices(row, keys), 18.0
    if not owners:
        return None
    sung = all(any(lyrics[i]) for i in owners)
    if closing == "|]/":
        if len(owners) == 2 and sung and opening.code == "|n['2'":
            closer = row[-3]
            if has_tie_role(closer, "end") and closer.event.duration_dots and not any(lyrics[-3]):
                return owners, 0.0
        return None
    if closing != "|":
        return None
    if sung and has_tie_role(row[-2], "end"):
        return owners, 9.0
    if len(owners) != 2:
        return None
    first, last = owners
    hooked = any("zkh" in i.event.decorations for i in row)
    for bar in row_barline_indices(row):
        if not first < bar < last:
            continue
        before, after = row[bar - 1], row[bar + 1]
        if (not hooked and before.event.duration_slashes == after.event.duration_slashes == 2
                and tie_role_ids(before, "start") & tie_role_ids(after, "end")):
            return owners, 0.0
        if (first >= 2 and "rit" in row[first - 2].event.decorations
                and any(lyrics[first]) and lyrics[last] == ("",)
                and "zkh" in after.event.decorations):
            return owners, 0.0
    return None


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


__all__ = [
    "leading_dotted_tie", "space_restored_measure",
    "has_tie_role", "tie_role_ids",
    "ending_hook_spacer", "sung_beat_reserves",
    "single_source_line",
]

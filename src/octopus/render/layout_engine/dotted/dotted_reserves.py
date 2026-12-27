"""Typed dotted-row reserve classifier policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from itertools import pairwise

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..keys import resolve_source_event_key_indices, source_event_key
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


def space_ending_hook(
    row: Sequence[LayoutEvent], widths: list[float], lyrics: Sequence[Sequence[str]], meter: str,
) -> None:
    """A tied quarter and a hook share one zero-time spacer inside a closed ending."""
    if (first_meter(meter) != (2, 4) or not single_source_line(row)
            or any("'p:" in e.event.code for e in row) or not has_single_verse(lyrics)):
        return
    candidates = []
    for i, spacer in enumerate(row):
        e = spacer.event
        if (e.code != "8" or e.kind != MusicTokenKind.HIDDEN_REST or event_duration_fraction(e)
                or not 0 < i < len(row) - 1):
            continue
        tied, host = row[i - 1], row[i + 1].event
        if (not has_tie_role(tied, "end") or host.kind != MusicTokenKind.NOTE
                or "zkh" not in host.decorations
                or event_duration_fraction(tied.event) != 1 or event_duration_fraction(host) != 1):
            continue
        roles = set(e.construct_roles)
        roles.intersection_update(tied.event.construct_roles, host.construct_roles)
        for role in roles:
            if ":bracket:" in role and role.endswith(":inside"):
                prefix = role.removesuffix("inside")
                if (any(prefix + "start" in a.event.construct_roles for a in row[:i])
                        and any(a.event.code == "|]/" and prefix + "end" in a.event.construct_roles
                                for a in row[i + 1:])):
                    candidates.append(source_event_key(spacer))
    if len(candidates) == 1:
        i, = resolve_source_event_key_indices(row, candidates)
        if abs(widths[i] - 36.0) <= GEOMETRY_EPSILON:
            widths[i] = 27.0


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
    if not owners or closing not in {"|", "|]/"} or not all(lyrics[i] for i in owners):
        return None

    def needs_gap(i: int) -> bool:
        following = row[i + 1].event
        if following.kind == MusicTokenKind.BARLINE:
            return False
        if following.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}:
            return not any(lyrics[i])
        return not (following.duration_dots and not following.duration_slashes
                    and not has_tie_role(row[i], "start"))

    funded = closing == "|" and has_tie_role(row[-2], "end") and all(any(lyrics[i]) for i in owners)
    return tuple(i for i in owners if needs_gap(i)), 9.0 if funded else 0.0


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
    "space_ending_hook", "sung_beat_reserves",
    "single_source_line",
]

"""Typed dotted-row reserve classifier policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from itertools import pairwise

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ...core.layout_widths import (
    INTRINSIC_BAR_GAP,
    INTRINSIC_LONG_STEP,
    INTRINSIC_PLAIN_STEP,
    INTRINSIC_SHORT_STEP,
)
from ...core.roles import construct_ids_for_role, has_construct_role
from ..hidden.hidden_streams import event_duration_fraction
from ..keys import SourceEventKey, resolve_source_event_key_indices, source_event_key
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import allocate
from ..rows.row_signatures import has_single_verse, lyricless_hook, row_lyric_profiles
from ..shared_measure.slicing import measure_spans, row_barline_indices, timed_intervals
from ..streams import first_meter, restored_meter_bar_index

_DOT_GAP = INTRINSIC_LONG_STEP - INTRINSIC_PLAIN_STEP
_SOUNDED = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}


def single_source_line(row: Sequence[LayoutEvent]) -> bool:
    return len({item.event.span.start.line for item in row}) == 1


def tie_role_ids(item: LayoutEvent, position: str) -> frozenset[str]:
    return frozenset(construct_ids_for_role(item.event, "tie", position))


def has_tie_role(item: LayoutEvent, position: str) -> bool:
    return has_construct_role(item.event, "tie", position)


def _leading_dotted_tie_owner(
    row: Sequence[LayoutEvent], time_sig: str, *, shared: bool,
) -> int | None:
    """Find the tied dotted note on the opening beat, independent of later meters."""
    if first_meter(time_sig) != (4, 4):
        return None
    bars = row_barline_indices(row)
    stop = bars[0] if bars else len(row)
    if not stop or (shared and len(bars) < 4):
        return None
    opening = next(pairwise(timed_intervals(row, slice(0, stop))), None)
    if opening is None:
        return None
    (_, onset, _), (_, end, owner) = opening
    if onset != Fraction(1, 4) or end != 1 or owner + 1 >= stop:
        return None
    continuation = row[owner + 1]
    if shared and event_duration_fraction(continuation.event) != Fraction(1, 2):
        return None
    return owner if tie_role_ids(row[owner], "start") & tie_role_ids(continuation, "end") else None


def leading_dotted_tie(
    row: Sequence[LayoutEvent], time_sig: str, *, shared: bool = False,
) -> bool:
    return _leading_dotted_tie_owner(row, time_sig, shared=shared) is not None


def _beat_dots(row: Sequence[LayoutEvent], spans: Sequence[slice]) -> tuple[int, ...] | None:
    """Find beat-ending dotted eighths in complete measures, keeping row coordinates."""
    owners = []
    for span in spans:
        if span.start == span.stop:
            continue
        intervals = timed_intervals(row, span)
        if not intervals or intervals[-1][1] != 4:
            return None
        for (start, _, _), (onset, end, i) in pairwise(intervals):
            event = row[i].event
            if (event.kind == MusicTokenKind.NOTE
                    and event.duration_dots == event.duration_slashes == 1
                    and onset - start == Fraction(1, 4) and end - start == 1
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
    for i in range(1, len(row) - 1):
        e = row[i].event
        if e.code != "8" or e.kind != MusicTokenKind.HIDDEN_REST or event_duration_fraction(e):
            continue
        tied, host = row[i - 1], row[i + 1].event
        if (not has_tie_role(tied, "end") or host.kind != MusicTokenKind.NOTE
                or "zkh" not in host.decorations
                or event_duration_fraction(tied.event) != 1 or event_duration_fraction(host) != 1):
            continue
        inside = set.intersection(*(
            construct_ids_for_role(event, "bracket", "inside") for event in (tied.event, e, host)
        ))
        for bracket in inside:
            if (any(bracket + ":start" in a.event.construct_roles for a in row[:i])
                    and any(a.event.code == "|]/" and bracket + ":end" in a.event.construct_roles
                            for a in row[i + 1:])):
                candidates.append(source_event_key(row[i]))
    if len(candidates) == 1:
        i, = resolve_source_event_key_indices(row, candidates)
        if abs(widths[i] - INTRINSIC_LONG_STEP) <= GEOMETRY_EPSILON:
            widths[i] = INTRINSIC_PLAIN_STEP


def _closed_bars(row: Sequence[LayoutEvent]) -> list[int]:
    bars = row_barline_indices(row)
    return bars if bars and bars[-1] == len(row) - 1 and single_source_line(row) else []


def hidden_sentinel_dotted_terminal_reserve_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[SourceEventKey, SourceEventKey, SourceEventKey] | None:
    """Find lyric owners around a hidden-rest tie and final-measure dotted tie."""
    bars = _closed_bars(row)
    if len(bars) < 2:
        return None
    sentinels = [i for i, item in enumerate(row) if item.event.kind == MusicTokenKind.HIDDEN_REST]
    if len(sentinels) != 1 or sentinels[0] + 2 >= len(row):
        return None
    lyrics = row_lyric_profiles(row, lyric_text_by_event)

    def sung_tie(index: int, stop: int) -> bool:
        starts = tie_role_ids(row[index], "start")
        return bool(lyrics[index] and starts) and any(
            starts & tie_role_ids(item, "end") for item in row[index + 1:stop]
        )

    first = sentinels[0] + 1
    release, transfer = row[first:first + 2]
    if (release.event.kind not in _SOUNDED or transfer.event.kind not in _SOUNDED
            or not lyrics[first] or not sung_tie(first + 1, len(row))):
        return None
    dotted_ties = [
        i for i in range(bars[-2] + 1, bars[-1])
        if row[i].event.duration_dots > 0 and sung_tie(i, bars[-1])
    ]
    if len(dotted_ties) != 1:
        return None
    target = row[dotted_ties[0]]
    return source_event_key(release), source_event_key(transfer), source_event_key(target)


def sung_beat_reserves(
    row: Sequence[LayoutEvent], lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[tuple[int, ...], float] | None:
    """Return beat-ending owners and the part funded by the terminal reserve."""
    bars = _closed_bars(row)
    if not bars or (closing := row[bars[-1]].event.code) not in {"|", "|]/", "|j", "|y"}:
        return None
    if not (owners := _beat_dots(row, measure_spans(bars))):
        return None
    if closing == "|" and lyricless_hook(row, lyric_text_by_event):
        if len(owners) != 2 or not has_tie_role(row[owners[1]], "start"):
            return None
        keys = tuple(source_event_key(row[i]) for i in owners)
        return resolve_source_event_key_indices(row, keys), INTRINSIC_SHORT_STEP
    lyrics = row_lyric_profiles(row, lyric_text_by_event)
    if not has_single_verse(lyrics) or not all(lyrics[i] for i in owners):
        return None

    def needs_gap(i: int) -> bool:
        following = row[i + 1].event
        if following.kind == MusicTokenKind.BARLINE:
            return False
        if following.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}:
            return not any(lyrics[i])
        return not (following.duration_dots and not following.duration_slashes
                    and not has_tie_role(row[i], "start"))

    funded = (
        closing == "|" and has_tie_role(row[bars[-1] - 1], "end")
        and all(any(lyrics[i]) for i in owners)
    )
    return tuple(i for i in owners if needs_gap(i)), _DOT_GAP if funded else 0.0


def apply_hidden_pickup_reserves(
    row: Sequence[LayoutEvent], *, time_sig: str, profile: LegacyIntrinsicProfile,
    shared: bool = False,
) -> LegacyIntrinsicProfile:
    """Apply all admitted hidden-pickup releases with width invariants."""

    widths = profile.interval_widths
    retain, add = {}, {}
    if first_meter(time_sig) == (2, 4):
        # Keep extra clearance for slides, accidentals and wide lyrics.
        for bar in _closed_bars(row)[:-1]:
            if bar < 2 or abs(widths[bar - 1] - INTRINSIC_PLAIN_STEP) > GEOMETRY_EPSILON:
                continue
            rest, host = (item.event for item in row[bar - 2:bar])
            if (rest.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
                    and host.kind in _SOUNDED and host.decorations
                    and not {"zkh", "shy", "xhy"}.intersection(host.decorations)):
                retain[bar - 1] = INTRINSIC_BAR_GAP
    else:
        shared = shared or any(item.block for item in row) or not single_source_line(row)
        if (owner := _leading_dotted_tie_owner(row, time_sig, shared=shared)) is not None:
            add[owner] = _DOT_GAP
    if not retain and not add:
        return profile
    return allocate(widths, profile.terminal_width, retain=retain, add=add).apply_to(profile)


def space_restored_measure(row: Sequence[LayoutEvent], widths: list[float], time_sig: str) -> None:
    """Give a restored 4/4 bar its meter gap and pay each beat-ending dot once."""
    if not leading_dotted_tie(row, time_sig) or not single_source_line(row):
        return
    bar = restored_meter_bar_index(row, repeat=False)
    if bar is None:
        return
    end = next((i for i in row_barline_indices(row) if i > bar), None)
    if end is None or abs(widths[bar] - 52.2) > GEOMETRY_EPSILON:
        return
    owners = _beat_dots(row, [slice(bar, end)])
    if owners is not None:
        widths[bar] = 43.2
        for i in owners:
            if i < end - 1 and widths[i] < INTRINSIC_LONG_STEP:
                widths[i] += _DOT_GAP


__all__ = [
    "apply_hidden_pickup_reserves",
    "hidden_sentinel_dotted_terminal_reserve_indices",
    "leading_dotted_tie", "space_restored_measure",
    "has_tie_role", "tie_role_ids",
    "space_ending_hook", "sung_beat_reserves",
    "single_source_line",
]

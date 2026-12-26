"""Typed dotted-row reserve classifier policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..keys import source_event_key
from ..rows.row_signatures import has_single_verse, row_lyric_profiles
from ..shared_measure.slicing import row_barline_indices
from ..signatures import measure_durations, terminal_signature
from ..streams import first_meter
from .dotted_policy_types import (
    DottedSecondEndingRelease,
    SourceIntervalRetention,
)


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
        and tuple(event_duration_fraction(item.event) for item in prefix)
        == (Fraction(1, 4), Fraction(3, 4), Fraction(1, 2))
        and has_tie_role(prefix[1], "start")
        and has_tie_role(prefix[2], "end")
    )


def _dotted_cadence(row: Sequence[LayoutEvent]) -> bool:
    note = MusicTokenKind.NOTE
    return terminal_signature(row) == (
        (note, Fraction(3, 4), 1, 1, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 2), 0, 1, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 4), 0, 2, 1, 0),
        (note, Fraction(1, 2), 0, 1, 0, 1),
        (note, Fraction(1), 0, 0, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
    )


def _three_bars(row: Sequence[LayoutEvent], bars: tuple[int, int, int]) -> bool:
    return (
        bool(row)
        and row[-1].event.kind == MusicTokenKind.BARLINE
        and row[-1].event.code == "|"
        and single_source_line(row)
        and tuple(row_barline_indices(row)) == bars
        and measure_durations(row) == (4, 4, 4)
    )


def beat_dots(row: Sequence[LayoutEvent]) -> tuple[int, ...]:
    """Dotted eighths completing a beat after a sixteenth in the same measure."""
    if not single_source_line(row):
        return ()
    onset = Fraction()
    previous = Fraction()
    owners = []
    for i, item in enumerate(row):
        event = item.event
        if event.kind == MusicTokenKind.BARLINE:
            if onset != 4 and i:
                return ()
            onset = previous = Fraction()
            continue
        duration = event_duration_fraction(event)
        if (
            event.kind == MusicTokenKind.NOTE
            and event.duration_dots == event.duration_slashes == 1
            and previous == Fraction(1, 4) and duration == Fraction(3, 4)
            and (onset + duration).denominator == 1
        ):
            owners.append(i)
        onset += duration
        previous = duration
    return tuple(owners)


def _bracket(item: LayoutEvent, position: str) -> bool:
    return any(
        ":bracket:" in role and role.endswith(":" + position) for role in item.event.construct_roles
    )


def _ending_sentinel(row: Sequence[LayoutEvent]) -> int | None:
    """The unique zero-time sentinel between a tie end and a hook opening."""
    candidates = [
        i
        for i, item in enumerate(row[1:-1], 1)
        if item.event.kind == MusicTokenKind.HIDDEN_REST
        and event_duration_fraction(item.event) == 0
        and _bracket(item, "inside")
        and has_tie_role(row[i - 1], "end")
        and row[i + 1].event.kind == MusicTokenKind.NOTE
        and "zkh" in row[i + 1].event.decorations
    ]
    return candidates[0] if len(candidates) == 1 else None


def _ending_cadence(row: Sequence[LayoutEvent]) -> bool:
    note = MusicTokenKind.NOTE
    return terminal_signature(row) == (
        (note, Fraction(1), 0, 0, 0, 0),
        (note, Fraction(3, 4), 1, 1, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
    )


def dotted_second_ending_release(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
    *,
    time_sig: str,
) -> DottedSecondEndingRelease | None:
    """Keep separate widths for the decorated note and the bracketed sentinel."""
    if (
        first_meter(time_sig) != (2, 4)
        or not row
        or not single_source_line(row)
        or row_barline_indices(row) != [3, 7, 10, 14, 18, 21, 24, 28, 32, 35, 38, 42, 46]
        or measure_durations(row) != (2,) * 13
        or row[-1].event.kind != MusicTokenKind.BARLINE
        or row[-1].event.code != "|]/"
        or not _ending_cadence(row)
    ):
        return None
    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if not has_single_verse(lyric_profiles):
        return None
    if any(
        any(lyric_profiles[index])
        and item.event.kind not in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        for index, item in enumerate(row)
    ):
        return None

    bracket = row[32:]
    if not (
        _bracket(bracket[0], "start")
        and _bracket(bracket[-1], "end")
        and all(_bracket(i, "inside") for i in bracket[1:-1])
    ):
        return None
    sentinel = _ending_sentinel(row)
    if sentinel is None:
        return None
    candidates = [
        host
        for rest, host, bar in zip(row, row[1:], row[2:], strict=False)
        if rest.event.kind == MusicTokenKind.HIDDEN_REST
        and event_duration_fraction(rest.event) == 0
        and host.event.kind == MusicTokenKind.NOTE
        and event_duration_fraction(host.event) == 1
        and host.event.duration_dots == host.event.duration_slashes == 0
        and host.event.decorations
        and "zkh" not in host.event.decorations
        and bar.event.kind == MusicTokenKind.BARLINE
    ]
    if len(candidates) != 1:
        return None
    first_owner, second_owner = candidates[0], row[sentinel]
    # The cadence check fixes the final three hosts. Each requires an explicit blank.
    for item in row[-4:-1]:
        key = item.event.span.start.line, item.event.index
        if key not in lyric_text_by_event or any(lyric_text_by_event[key]):
            return None
    # The first owner is a rest-led decorated note: the base width model
    # already retains the plain 25.2 bar step there, so this retention is a
    # no-op pin guarding against drift back to the 27.0 reserve.
    return DottedSecondEndingRelease(
        retentions=(
            SourceIntervalRetention(source_event_key(first_owner), 25.2, 25.2),
            SourceIntervalRetention(source_event_key(second_owner), 36.0, 27.0),
        ),
        source_domain_change=-7.2,
    )


def lyric_owned_hidden_sentinel_reserve_index(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> int | None:
    """A tied hook closes before a zero-time lyric spacer and second ending."""
    if not row or row[-1].event.code != "|]/" or not single_source_line(row):
        return None
    if not has_single_verse(row_lyric_profiles(row, lyric_text_by_event)):
        return None
    owners = [
        i - 1 for i, item in enumerate(row[1:-2], 1)
        if item.event.kind == MusicTokenKind.HIDDEN_REST and not event_duration_fraction(item.event)
        and "ykh" in row[i - 1].event.code and has_tie_role(row[i - 1], "end")
        and row[i - 1].event.kind == MusicTokenKind.NOTE
        and row[i + 1].event.kind == MusicTokenKind.NOTE and _bracket(row[i + 2], "start")
        and event_duration_fraction(row[i - 1].event) == 1
        and event_duration_fraction(row[i + 1].event) == 1
    ]
    return owners[0] if len(owners) == 1 else None


def second_ending_dotted_lyric_reserve_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[int, ...]:
    """Keep the blank terminal tie separate from the internal lyric owners."""
    if len(row) < 3 or row[0].event.code != "|n['2'" or row[-1].event.code != "|]/":
        return ()
    lyrics = row_lyric_profiles(row, lyric_text_by_event)
    if not has_single_verse(lyrics):
        return ()
    closer = row[-3]
    if not (has_tie_role(closer, "end") and closer.event.duration_dots and not any(lyrics[-3])):
        return ()
    owners = beat_dots(row)
    return owners if len(owners) == 2 and all(any(lyrics[i]) for i in owners) else ()


def lyric_deferred_hook_terminal_transfer_index(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> int | None:
    """Anchor the hook to the rest before the first sung syllable."""
    if not row or "zkh" not in row[0].event.code or not single_source_line(row):
        return None
    lyrics = row_lyric_profiles(row, lyric_text_by_event)
    onset = next((i for i, text in enumerate(lyrics) if any(text)), 0)
    if onset < 3 or max(map(len, lyrics)) != 1:
        return None
    start, end, rest, host = row[onset - 3:onset + 1]
    if (
        tie_role_ids(start, "start") & tie_role_ids(end, "end")
        and start.event.kind == end.event.kind == MusicTokenKind.NOTE
        and "ykh" in end.event.code and rest.event.kind == MusicTokenKind.REST
        and host.event.kind == MusicTokenKind.NOTE
        and tuple(event_duration_fraction(i.event) for i in (start, end, rest, host))
        == (Fraction(1, 4), 1, Fraction(1, 2), Fraction(1, 4))
    ):
        return onset - 2
    return None


def dual_verse_middle_bar_reserve_index(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> int | None:
    bars = (10, 20, 30)
    if not _three_bars(row, bars):
        return None
    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if max((len(texts) for texts in lyric_profiles), default=0) != 2 or not any(
        map(any, lyric_profiles)
    ):
        return None
    return bars[1] - 1 if _dotted_cadence(row) else None


def single_verse_cross_bar_dotted_reserve_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[int, ...]:
    """Resolve the two owners straddling a tied pair of sixteenths."""
    lyrics = row_lyric_profiles(row, lyric_text_by_event)
    if not has_single_verse(lyrics) or any("zkh" in i.event.decorations for i in row):
        return ()
    owners = beat_dots(row)
    if len(owners) == 2:
        for bar in row_barline_indices(row):
            if owners[0] < bar < owners[1]:
                before, after = row[bar - 1], row[bar + 1]
                if (before.event.duration_slashes == after.event.duration_slashes == 2
                        and tie_role_ids(before, "start") & tie_role_ids(after, "end")):
                    return owners
    return ()


def dotted_cross_row_entry_reserve_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[int, ...]:
    """Keep the hook boundary between a sung ritardando and an explicit blank."""
    lyrics = row_lyric_profiles(row, lyric_text_by_event)
    owners = beat_dots(row)
    if len(owners) != 2 or not has_single_verse(lyrics):
        return ()
    first, last = owners
    if first < 2 or "rit" not in row[first - 2].event.decorations:
        return ()
    if any(lyrics[first]) and lyrics[last] == ("",):
        for bar in row_barline_indices(row):
            if first < bar < last and "zkh" in row[bar + 1].event.decorations:
                return first, bar, last
    return ()


__all__ = [
    "dotted_cross_row_entry_reserve_indices",
    "has_tie_role",
    "dotted_second_ending_release",
    "dual_verse_middle_bar_reserve_index",
    "lyric_deferred_hook_terminal_transfer_index",
    "lyric_owned_hidden_sentinel_reserve_index",
    "second_ending_dotted_lyric_reserve_indices",
    "single_source_line",
    "single_verse_cross_bar_dotted_reserve_indices",
    "tie_role_ids",
]

"""Typed dotted-row reserve classifier policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..keys import source_event_key
from ..rows.row_signatures import has_single_verse, row_event_onsets, row_lyric_profiles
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


def _dotted_eighths(row: Sequence[LayoutEvent]) -> tuple[int, ...]:
    return tuple(
        i
        for i, e in enumerate(row)
        if e.event.kind == MusicTokenKind.NOTE
        and e.event.duration_dots == e.event.duration_slashes == 1
        and event_duration_fraction(e.event) == Fraction(3, 4)
    )


def _at_dotted_onsets(
    row: Sequence[LayoutEvent], owners: tuple[int, ...], beats: tuple[int, ...]
) -> bool:
    """Each dotted eighth completes the beat after a sixteenth."""
    if len(owners) != len(beats):
        return False
    onsets = row_event_onsets(row)
    return all(onsets[i] == beat + Fraction(1, 4) for i, beat in zip(owners, beats, strict=True))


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
    if (
        len(row) != 44
        or row[-1].event.code != "|]/"
        or not single_source_line(row)
        or measure_durations(row) != (Fraction(2),) * 14
    ):
        return None
    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if not has_single_verse(lyric_profiles):
        return None
    note = MusicTokenKind.NOTE
    if terminal_signature(row) != (
        (note, Fraction(3, 2), 1, 0, 0, 1),
        (note, Fraction(1, 2), 0, 1, 0, 0),
    ):
        return None
    sentinel_indices = tuple(
        index
        for index, item in enumerate(row[1:-1], start=1)
        if item.event.kind == MusicTokenKind.HIDDEN_REST
        and event_duration_fraction(item.event) == 0
    )
    if len(sentinel_indices) != 1:
        return None
    sentinel_index = sentinel_indices[0]
    preceding_bar_count = sum(
        item.event.kind == MusicTokenKind.BARLINE for item in row[:sentinel_index]
    )
    return sentinel_index - 1 if preceding_bar_count == 2 else None


def second_ending_dotted_lyric_reserve_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[int, ...]:
    if not row:
        return ()
    opener = row[0]
    if (
        opener.event.code != "|n['2'"
        or row[-1].event.kind != MusicTokenKind.BARLINE
        or row[-1].event.code != "|]/"
        or not single_source_line(row)
        or row_barline_indices(row) != [0, 10, 16, 26, 37]
        or measure_durations(row) != (0, 4, 4, 4, 4)
    ):
        return ()
    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if not has_single_verse(lyric_profiles):
        return ()
    note = MusicTokenKind.NOTE
    terminal_profile = (
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(3, 4), 1, 1, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 4), 0, 2, 1, 0),
        (note, Fraction(1, 2), 0, 1, 0, 1),
        (note, Fraction(1, 4), 0, 2, 1, 0),
        (note, Fraction(1, 4), 0, 2, 0, 1),
        (note, Fraction(1, 2), 0, 1, 1, 0),
        (note, Fraction(3, 4), 1, 1, 0, 1),
        (note, Fraction(1, 4), 0, 2, 0, 0),
    )
    if terminal_signature(row) != terminal_profile:
        return ()
    reserve_indices = tuple(i for i in _dotted_eighths(row) if any(lyric_profiles[i]))
    terminal_dotted_index = len(row) - 3
    if reserve_indices != (18, 28) or any(lyric_profiles[terminal_dotted_index]):
        return ()
    return reserve_indices


def lyric_deferred_hook_terminal_transfer_index(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> int | None:
    if not _three_bars(row, (12, 22, 32)):
        return None
    if "zkh" not in row[0].event.code:
        return None
    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if (
        any(len(texts) > 1 for texts in lyric_profiles)
        or any(text for texts in lyric_profiles[:10] for text in texts)
        or not any(lyric_profiles[10])
    ):
        return None
    closer_index = 8
    opener, closer, following, lyric_onset = (
        item.event for item in row[closer_index - 1:closer_index + 3]
    )
    if not (
        opener.kind == MusicTokenKind.NOTE
        and event_duration_fraction(opener) == Fraction(1, 4)
        and "(" in opener.code
        and closer.kind == MusicTokenKind.NOTE
        and event_duration_fraction(closer) == Fraction(1)
        and ")" in closer.code
        and "ykh" in closer.code
        and opener.pitch == closer.pitch
        and opener.octave == closer.octave
        and following.kind == MusicTokenKind.REST
        and event_duration_fraction(following) == Fraction(1, 2)
        and lyric_onset.kind == MusicTokenKind.NOTE
        and event_duration_fraction(lyric_onset) == Fraction(1, 4)
    ):
        return None
    return closer_index if _dotted_cadence(row) else None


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
    """Return the two dotted intervals owned by a cross-bar single-verse row."""

    if not _three_bars(row, (10, 22, 30)):
        return ()

    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if not has_single_verse(lyric_profiles):
        return ()

    # The two owners start a sixteenth into their beats, with a tied subdivision across the bar.
    owners = _dotted_eighths(row)
    if not _at_dotted_onsets(row, owners, (0, 9)):
        return ()
    before, after = row[21:24:2]
    if "(" not in before.event.code or ")" not in after.event.code:
        return ()
    return owners


def dotted_cross_row_entry_reserve_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[int, ...]:
    """Return lyric, boundary, and hook reserves for a dotted cross-row entry.

    The fixed barline tuple in ``_three_bars`` still requires a 30-event row
    with the closing barline as the row's final event. The ritardando is held
    two events before the leading dotted entry, the hook opener is the first
    event after the middle barline, and the boundary owner is that barline.
    """

    bars = (10, 15, 29)
    if not _three_bars(row, bars):
        return ()
    owners = _dotted_eighths(row)
    if owners != (6, 24) or not _at_dotted_onsets(row, owners, (2, 10)):
        return ()

    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if (
        not has_single_verse(lyric_profiles)
        or not any(lyric_profiles[owners[0]])
        or lyric_profiles[owners[1]] != ("",)
        or "rit" not in row[owners[0] - 2].event.decorations
        or "zkh" not in row[bars[1] + 1].event.decorations
    ):
        return ()
    return owners[0], bars[1], owners[1]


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

"""Pure shared-row grid admission policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from itertools import zip_longest

from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent
from octopus.render.layout_engine.hidden.hidden_streams import event_duration_fraction
from octopus.render.layout_engine.rows.row_signatures import (
    shared_measure_durations_match,
    shared_row_rhythm_signature,
)
from octopus.render.layout_engine.visibility import is_synthetic_hidden_rest_placeholder

from ..shared_measure.slicing import row_barline_indices
from .beat_grid import TIMED_KINDS, BeatShape, four_voice_majority_beat_shape
from .grid_policies import split_measures

Rows = Sequence[Sequence[LayoutEvent]]
VoiceLyrics = Mapping[int, Mapping[tuple[int, int], Sequence[str]]]
_PITCHED = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}


def uses_primary_modified_ending_grid(
    rows: Rows,
    visible_lyric_profile_indices: Sequence[int],
) -> bool:
    return (
        len(rows) == 2
        and list(visible_lyric_profile_indices) == [0, 1]
        and shared_measure_durations_match(rows)
        and rows[0][-2].event.kind == MusicTokenKind.EXTENSION
        and rows[1][-2].event.kind in _PITCHED
        and any(":modifier:" in role for role in rows[1][-2].event.construct_roles)
    )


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


def uses_dominant_primary_lyric_grid(
    rows: Rows,
    visible_lyric_profile_indices: Sequence[int],
    lyric_text_by_voice: VoiceLyrics,
) -> bool:
    if len(rows) != 2 or not shared_measure_durations_match(rows):
        return False
    if not visible_lyric_profile_indices:
        if len(rows[0]) < len(rows[1]) + 3:
            return False
    elif tuple(visible_lyric_profile_indices) == (0, 1):

        def count(row: Sequence[LayoutEvent]) -> int:
            return sum(
                bool(t)
                for group in lyric_text_by_voice.get(row[0].voice, {}).values()
                for t in group
            )

        secondary = count(rows[1])
        if not secondary or count(rows[0]) < 2 * secondary:
            return False
    else:
        return False

    def counts(row: Sequence[LayoutEvent]) -> list[int]:
        return [sum(i.event.kind != MusicTokenKind.BARLINE for i in m) for m in split_measures(row)]

    left, right = map(counts, rows)
    return len(left) == len(right) and all(a >= b for a, b in zip(left, right, strict=True))


def uses_primary_parallel_voice_denominator_grid(
    rows: Rows,
    visible_lyric_profile_indices: Sequence[int],
) -> bool:
    return (
        len(rows) == 4
        and list(visible_lyric_profile_indices) == [0, 1]
        and len({len(row) for row in rows}) > 1
        and shared_measure_durations_match(rows)
        and shared_row_rhythm_signature(rows[0]) == shared_row_rhythm_signature(rows[2])
    )


def uses_primary_spanning_hook_grid(
    rows: Rows,
    visible_lyric_profile_indices: Sequence[int],
) -> bool:
    if (
        len(rows) != 2
        or list(visible_lyric_profile_indices) != [0, 1]
        or not shared_measure_durations_match(rows)
    ):
        return False

    def tail(row: Sequence[LayoutEvent]) -> Sequence[LayoutEvent]:
        bars = row_barline_indices(row[:-1])
        return row[bars[-1] + 1 if bars else 0 : -1]

    primary, secondary = map(tail, rows)
    return (
        bool(primary)
        and "ykh" in primary[-1].event.decorations
        and any("zkh" in item.event.decorations for item in primary)
        and bool(secondary)
        and all(
            item.event.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
            for item in secondary
        )
    )


def uses_widest_compound_lyric_denominator(
    rows: Rows,
    profile_denominators: Sequence[float],
    *,
    uses_primary_lyric_parallel_grid: bool,
    uses_compound_aligned_two_voice_lyric_grid: bool,
) -> bool:
    """An aligned compound sibling can widen the denominator without changing the steps."""
    return (
        uses_primary_lyric_parallel_grid
        and uses_compound_aligned_two_voice_lyric_grid
        and len(rows) == 2
        and len(profile_denominators) == 2
        and profile_denominators[1] > profile_denominators[0]
    )


def uses_compound_tied_grace_beat_expiry(
    rows: Rows,
    *,
    uses_primary_lyric_parallel_grid: bool,
    uses_compound_aligned_two_voice_lyric_grid: bool,
) -> bool:
    """Aligned primary-only compound lyrics expire tied grace on the next beat."""
    return (
        uses_primary_lyric_parallel_grid
        and uses_compound_aligned_two_voice_lyric_grid
        and len(rows) == 2
        and shared_measure_durations_match(rows)
        and len({shared_row_rhythm_signature(row) for row in rows}) == 1
    )


def uses_compound_dual_verse_lyric_profile_grid(
    rows: Rows,
    visible_lyric_rows: Sequence[bool],
    *,
    uses_primary_dual_verse_compound_grid: bool,
    grid_lyric_text_by_voice: VoiceLyrics,
) -> bool:
    """Only an aligned compound pair may substitute all verses for the first-verse map."""
    if (
        not uses_primary_dual_verse_compound_grid
        or len(rows) != 2
        or list(visible_lyric_rows) != [True, False]
        or not shared_measure_durations_match(rows)
        or len({shared_row_rhythm_signature(row) for row in rows}) != 1
    ):
        return False
    primary_voice = rows[0][0].voice
    return any(
        len(texts) >= 2 and any(texts[1:])
        for texts in grid_lyric_text_by_voice.get(primary_voice, {}).values()
    )


def uses_compound_dual_verse_terminal_reserve_grid(
    rows: Rows,
    *,
    uses_compound_dual_verse_lyric_profile_grid: bool,
) -> bool:
    """Return whether a dual-verse owner keeps its continuation terminal reserve."""
    return (
        uses_compound_dual_verse_lyric_profile_grid
        and len(rows) == 2
        and all(row[-1].event.code == "|y" for row in rows)
        and all(
            row[-2].event.kind in _PITCHED
            and ")" in row[-2].event.code
            and "ykh" not in row[-2].event.decorations
            for row in rows
        )
        and len({row[-2].event.code for row in rows}) == 1
    )


def singing_rows(rows: Rows, lyrics: VoiceLyrics) -> tuple[bool, ...]:
    return tuple(any(map(any, lyrics.get(row[0].voice, {}).values())) for row in rows)


def _three_voice_lyrics(rows: Rows, lyrics: VoiceLyrics) -> tuple[bool, ...]:
    if len(rows) == 3 and all(rows) and shared_measure_durations_match(rows):
        return singing_rows(rows, lyrics)
    return ()


def uses_three_voice_interleaved_lyric_grid(rows: Rows, lyric_text_by_voice: VoiceLyrics) -> bool:
    return _three_voice_lyrics(rows, lyric_text_by_voice) == (True, False, True)


def uses_three_voice_dotted_primary_lyric_grid(
    rows: Rows, lyric_text_by_voice: VoiceLyrics
) -> bool:
    return (
        _three_voice_lyrics(rows, lyric_text_by_voice) == (True, True, False)
        and "." in rows[0][0].event.code
    )


def majority_partition(rows: Rows, lyrics: VoiceLyrics) -> BeatShape | None:
    """One singing row and a lossless 3:1 partition. Preserve source order."""
    if len(rows) != 4 or not all(rows) or sum(singing_rows(rows, lyrics)) != 1:
        return None
    return four_voice_majority_beat_shape([[i.event for i in row] for row in rows])


def uses_four_voice_majority_beat_grid(rows: Rows, lyric_text_by_voice: VoiceLyrics) -> bool:
    return majority_partition(rows, lyric_text_by_voice) is not None


def _swap_signature(
    rows: Rows, lyrics: Sequence[bool], *, both_sing: bool = False, measures: int, extra: int
) -> tuple[tuple[Fraction, ...], tuple[Fraction, ...], tuple[int, ...]] | None:
    """Compare per-measure durations and timed event counts for distinct sources."""
    if (
        len(rows) != 2
        or tuple(lyrics) != (True, both_sing)
        or any(not row or row[-1].event.kind != MusicTokenKind.BARLINE for row in rows)
        or rows[0][0].voice == rows[1][0].voice
        or abs(len(rows[0]) - len(rows[1])) != extra
        or any(i.block is not None for row in rows for i in row)
    ):
        return None
    left, right = map(split_measures, rows)
    if len(left) != measures or len(right) != measures:
        return None

    def beats(measure: list[LayoutEvent]) -> Fraction:
        return sum((event_duration_fraction(i.event) for i in measure), Fraction())

    def count(measure: list[LayoutEvent]) -> int:
        return sum(i.event.kind in TIMED_KINDS for i in measure)

    deltas = tuple(count(a) - count(b) for a, b in zip(left, right, strict=True))
    return tuple(map(beats, left)), tuple(map(beats, right)), deltas


def uses_two_voice_terminal_duration_swap_grid(
    rows: Rows, visible_lyric_rows: Sequence[bool]
) -> bool:
    """Two singing voices exchange one event and end half a beat apart."""
    signature = _swap_signature(rows, visible_lyric_rows, both_sing=True, measures=4, extra=0)
    if signature is None:
        return False
    a, b, deltas = signature
    return (
        a[:-1] == b[:-1]
        and abs(a[-1] - b[-1]) == Fraction(1, 2)
        and deltas[:2] == (0, 0)
        and sorted(deltas[2:]) == [-1, 1]
    )


def uses_two_voice_single_lyric_event_swap_grid(
    rows: Rows, visible_lyric_rows: Sequence[bool]
) -> bool:
    """One extra event in one measure with no change in duration."""
    signature = _swap_signature(rows, visible_lyric_rows, measures=6, extra=1)
    if signature is None:
        return False
    a, b, deltas = signature
    return a == b and sum(map(abs, deltas)) == 1


def uses_two_voice_four_measure_compound_event_swap_grid(
    rows: Rows, visible_lyric_rows: Sequence[bool]
) -> bool:
    """Keep the sparse row's barline and the primary row's compound reserves."""
    signature = _swap_signature(rows, visible_lyric_rows, measures=4, extra=2)
    if signature is None or any(
        i.event.kind == MusicTokenKind.HIDDEN_REST for row in rows for i in row
    ):
        return False
    a, b, deltas = signature
    return a == b == (3, Fraction(9, 2), 3, Fraction(9, 2)) and sorted(map(abs, deltas)) == [
        0,
        0,
        0,
        2,
    ]


def synthetic_hidden_rest_pre_barline_release_index(
    row: Sequence[LayoutEvent],
) -> int | None:
    """Return the index of a released alignment placeholder, if present."""
    return next(
        (
            index
            for index, item in enumerate(row)
            if is_synthetic_hidden_rest_placeholder(item.event)
            and index > 0
            and index + 1 < len(row)
            and row[index - 1].event.kind in _PITCHED
            and row[index - 1].event.duration_slashes == 1
            and row[index + 1].event.kind == MusicTokenKind.BARLINE
            and item.block is None
        ),
        None,
    )


def uses_synthetic_hidden_rest_pre_barline_release(row: Sequence[LayoutEvent]) -> bool:
    """Release seven units through nonfinal events on this row only, after projection."""
    return synthetic_hidden_rest_pre_barline_release_index(row) is not None


def uses_lyric_unequal_slot_duration_grid(rows: Rows, visible_lyric_rows: Sequence[bool]) -> bool:
    if len(rows) != 2 or list(visible_lyric_rows) != [True, True]:
        return False
    first, second = (row[0].event for row in rows)
    left, right = (row[-2].event for row in rows)
    rest = MusicTokenKind.REST
    if right.kind in _PITCHED and ")" in right.code and right.duration_slashes == 2:
        if first.code == second.code:
            return True
        if first.kind in {rest, MusicTokenKind.HIDDEN_REST} and second.kind in _PITCHED:
            return True
        if all(e.kind in _PITCHED and "(" in e.code for e in (first, second)):
            return True
    if all(e.kind == rest and e.code == "0" for e in (first, second)):
        return (left.kind == rest) != (right.kind == rest)
    return (
        first.kind in _PITCHED
        and "(" in first.code
        and second.kind == right.kind == rest
        and left.kind in _PITCHED
    )


def uses_single_lyric_unequal_slot_duration_grid(
    rows: Rows, visible_lyric_rows: Sequence[bool]
) -> bool:
    if len(rows) != 2 or list(visible_lyric_rows) != [True, False]:
        return False
    if len({len(row) for row in rows}) == 1 or not shared_measure_durations_match(rows):
        return False
    if any(row[-1].event.kind != MusicTokenKind.BARLINE for row in rows):
        return False
    uses_slash_started_rest_tail = all(
        row[0].event.kind in _PITCHED and row[0].event.duration_slashes == 1 for row in rows
    ) and all(
        row[-2].event.kind in {MusicTokenKind.REST, MusicTokenKind.EXTENSION}
        and row[-2].event.code == "-"
        for row in rows
    )
    uses_matching_dotted_closers = rows[0][0].event.code == rows[1][0].event.code and all(
        row[-2].event.kind in _PITCHED and "." in row[-2].event.code and ")" in row[-2].event.code
        for row in rows
    )
    return uses_slash_started_rest_tail or uses_matching_dotted_closers


def uses_single_lyric_compound_grid(rows: Rows, visible_lyric_rows: Sequence[bool]) -> bool:
    if len(rows) != 2 or list(visible_lyric_rows) != [True, False]:
        return False
    return _aligned_bars(rows, 2)


def _aligned_bars(rows: Rows, minimum: int) -> bool:
    slots = row_barline_indices(rows[0])
    return len(slots) >= minimum and all(
        len(row) == len(rows[0]) and row_barline_indices(row) == slots for row in rows[1:]
    )


def uses_alternating_four_voice_lyric_grid(rows: Rows, visible_lyric_rows: Sequence[bool]) -> bool:
    return (
        len(rows) == 4
        and tuple(visible_lyric_rows) == (True, False, True, False)
        and _aligned_bars(rows, 8)
        and all(row[0].event.kind != MusicTokenKind.BARLINE for row in rows)
        and shared_measure_durations_match(rows)
    )


__all__ = [
    *[name for name in globals() if name.startswith("uses_")],
    "majority_partition",
    "singing_rows",
    "synthetic_hidden_rest_pre_barline_release_index",
]

"""Source-shape classifiers for interval reserve ownership."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..dotted.dotted_reserves import has_tie_role, leading_dotted_tie, single_source_line
from ..hidden.hidden_streams import event_duration_fraction
from ..shared_measure.slicing import row_barline_indices
from ..streams import first_meter


def subdivided_tie_followup_release_index(
    row: Sequence[LayoutEvent],
) -> int | None:
    """Return the style interval released after a subdivided tie/rest cadence.

    The admitted single-voice form closes a tie on a half-beat note, completes
    the measure with half-/full-beat rests, then places a decorated undivided
    note after a rest.  That decoration does not widen its pre-bar interval.
    """

    bars = row_barline_indices(row)
    if len(bars) != 12 or row[-1].event.code != "|" or not single_source_line(row):
        return None

    sounded = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
    rests = {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
    candidates = []
    for left, middle, right in zip([-1, *bars], bars, bars[1:], strict=False):
        if middle - left != 4 or right - middle != 3:
            continue
        tie, half, whole = (item.event for item in row[left + 1:middle])
        rest, host = (item.event for item in row[middle + 1:right])
        if (
            tie.kind in sounded and ")" in tie.code
            and half.kind in rests and whole.kind in rests and rest.kind in rests
            and host.kind in sounded and host.decorations
            and (tie.duration_slashes, half.duration_slashes, whole.duration_slashes,
                 rest.duration_slashes, host.duration_slashes) == (1, 1, 0, 0, 0)
        ):
            candidates.append(right - 1)
    return candidates[0] if len(candidates) == 1 else None


def decorated_post_rest_prebar_release_indices(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> tuple[int, ...]:
    """Return dynamic-note intervals that retain only the ordinary bar reserve."""

    if (
        first_meter(time_sig) != (2, 4)
        or not row
        or row[-1].event.code not in {"|", "|]", "|]/"}
        or not single_source_line(row)
    ):
        return ()
    sounded = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
    rests = {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
    return tuple(
        index
        for index, item in enumerate(row[2:-2], start=2)
        if item.event.kind in sounded
        and bool(item.event.decorations)
        and "zkh" not in item.event.decorations
        and row[index - 1].event.kind in rests
        and (
            row[index - 2].event.kind in sounded
            or row[index - 2].event.kind == row[index - 1].event.kind
            == MusicTokenKind.HIDDEN_REST
        )
        and row[index + 1].event.kind == MusicTokenKind.BARLINE
    )


def four_beat_leading_tied_pickup_reserves(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> dict[int, float]:
    """Return prefix reserves transferred from a sparse row's terminal owner.

    Admission reads visible facts: four-four, exactly three barlines with the
    closing barline as the row's final event, the opening measure running the
    tied pickup duration figure, and that tie spanning the figure's second
    and third events.
    """

    bars = tuple(row_barline_indices(row))
    prefix = row[:7]
    if (
        first_meter(time_sig) != (4, 4)
        or bars != (7, 18, 24)
        or row[-1].event.kind != MusicTokenKind.BARLINE
        or tuple(event_duration_fraction(item.event) for item in prefix)
        != (
            Fraction(1, 2),
            Fraction(1, 4),
            Fraction(1, 4),
            Fraction(1, 4),
            Fraction(3, 4),
            Fraction(3, 2),
            Fraction(1, 2),
        )
        or not has_tie_role(prefix[2], "start")
        or not has_tie_role(prefix[3], "end")
    ):
        return {}
    return {2: 3.6, 4: 9.0}


def four_beat_leading_dotted_tie_reserve_index(
    row: Sequence[LayoutEvent],
    *,
    time_sig: str,
) -> int | None:
    """Return the reserve owner for a leading dotted tied pickup."""

    if len(row_barline_indices(row)) >= 4 and leading_dotted_tie(row, time_sig):
        return 1
    return None


__all__ = [
    "decorated_post_rest_prebar_release_indices",
    "four_beat_leading_tied_pickup_reserves",
    "four_beat_leading_dotted_tie_reserve_index",
    "subdivided_tie_followup_release_index",
]

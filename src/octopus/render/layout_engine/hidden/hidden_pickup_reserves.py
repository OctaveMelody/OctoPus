"""Reserve policies for lyric-owned hidden pickup and sentinel phrases."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..dotted.dotted_policy_types import SourceIntervalRetention
from ..dotted.dotted_reserves import (
    _bracket,
    _ending_cadence,
    _ending_sentinel,
    single_source_line,
)
from ..keys import source_event_key
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import allocate, apply_measured_reserves
from ..reserves.reserve_classifiers import (
    decorated_post_rest_prebar_release_indices,
    four_beat_leading_dotted_tie_reserve_index,
    four_beat_leading_tied_pickup_reserves,
    subdivided_tie_followup_release_index,
)
from ..rows.row_signatures import has_single_verse, row_lyric_profiles
from ..signatures import (
    measure_durations,
)
from ..streams import first_meter
from .hidden_streams import event_duration_fraction


def leading_first_ending_hidden_sentinel_release(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
    *,
    time_sig: str,
) -> SourceIntervalRetention | None:
    """Release the sentinel reserve in a leading first-ending continuation."""

    if (
        first_meter(time_sig) != (2, 4)
        or len(row) < 3
        or not single_source_line(row)
        or row[0].event.kind != MusicTokenKind.BARLINE
        or not _bracket(row[0], "start")
        or measure_durations(row) != (0,) + (2,) * 12
        or row[-1].event.code != "|"
        or not _ending_cadence(row)
        or not has_single_verse(row_lyric_profiles(row, lyric_text_by_event))
    ):
        return None
    ends = [i for i, item in enumerate(row[:-1]) if _bracket(item, "end")]
    index = _ending_sentinel(row)
    if (
        len(ends) != 1
        or index is None
        or index >= ends[0]
        or sum(i.event.kind == MusicTokenKind.HIDDEN_REST for i in row) != 1
    ):
        return None
    return SourceIntervalRetention(source_event_key(row[index]), 36.0, 27.0)


def repeated_hidden_pickup_releases(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
    *,
    time_sig: str,
) -> tuple[SourceIntervalRetention, ...]:
    """Release duplicated note-owned reserves in two hidden pickup phrases."""

    if (
        first_meter(time_sig) != (2, 4)
        or not row
        or not single_source_line(row)
        or row[-1].event.code != "|"
    ):
        return ()
    if not has_single_verse(row_lyric_profiles(row, lyric_text_by_event)):
        return ()
    candidates = tuple(
        index
        for index, item in enumerate(row[2:-1], start=2)
        if (
            item.event.kind == MusicTokenKind.NOTE
            and item.event.duration_slashes == 2
            and row[index - 1].event.kind == MusicTokenKind.REST
            and row[index - 1].event.duration_slashes == 2
            and row[index - 2].event.kind == MusicTokenKind.HIDDEN_REST
            and event_duration_fraction(row[index - 2].event) == 0
            and row[index + 1].event.kind == MusicTokenKind.BARLINE
        )
    )
    if len(candidates) != 2:
        return ()
    # Rest-led decorated notes already retain the plain 25.2 bar step in the
    # base width model; these retentions pin that value against drift.
    return tuple(
        SourceIntervalRetention(source_event_key(row[index]), 25.2, 25.2) for index in candidates
    )


def apply_hidden_pickup_reserves(
    row: list[LayoutEvent],
    lyric_text_by_event: dict[tuple[int, int], tuple[str, ...]],
    *,
    time_sig: str,
    profile: LegacyIntrinsicProfile,
) -> LegacyIntrinsicProfile:
    """Apply all admitted hidden-pickup releases with width invariants."""

    releases = repeated_hidden_pickup_releases(row, lyric_text_by_event, time_sig=time_sig)
    leading_release = leading_first_ending_hidden_sentinel_release(
        row, lyric_text_by_event, time_sig=time_sig
    )
    if leading_release is not None:
        releases = (leading_release, *releases)
    if releases:
        profile = apply_measured_reserves(
            row, profile, releases, label="hidden pickup",
            expected_delta=-9.0 if leading_release else 0.0,
        )
    pickup_reserves = four_beat_leading_tied_pickup_reserves(row, time_sig=time_sig)
    if pickup_reserves:
        profile = allocate(
            profile.interval_widths, profile.terminal_width,
            add=pickup_reserves, release=sum(pickup_reserves.values()),
        ).apply_to(profile)
    tie = four_beat_leading_dotted_tie_reserve_index(row, time_sig=time_sig)
    if tie is not None:
        profile = allocate(
            profile.interval_widths, profile.terminal_width, add={tie: 9.0}
        ).apply_to(profile)
    return profile


def apply_decorated_prebar_reserves(
    row: list[LayoutEvent],
    *,
    time_sig: str,
    profile: LegacyIntrinsicProfile,
) -> LegacyIntrinsicProfile:
    """Retain ordinary bar width after a rest-led decorated note."""

    owners = decorated_post_rest_prebar_release_indices(row, time_sig=time_sig)
    tie = subdivided_tie_followup_release_index(row)
    widths = profile.interval_widths
    targets = dict.fromkeys(owners, 25.2)
    if tie is not None and tie + 1 < len(widths) and tie not in targets:
        targets[tie] = widths[tie + 1]
    # Only release the plain style step. Preserve slide, accidental and lyric clearance.
    retain = {
        i: limit for i, limit in targets.items()
        if abs(widths[i] - 27.0) <= GEOMETRY_EPSILON and limit < widths[i]
        and not {"shy", "xhy"}.intersection(row[i].event.decorations)
    }
    if not retain:
        return profile
    return allocate(widths, profile.terminal_width, retain=retain).apply_to(profile)


__all__ = [
    "apply_decorated_prebar_reserves",
    "apply_hidden_pickup_reserves",
    "leading_first_ending_hidden_sentinel_release",
    "repeated_hidden_pickup_releases",
]

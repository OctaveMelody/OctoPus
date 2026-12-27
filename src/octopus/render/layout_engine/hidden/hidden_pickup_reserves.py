"""Reserve policies for lyric-owned hidden pickup and sentinel phrases."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..dotted.dotted_policy_types import PICKUPS
from ..dotted.dotted_reserves import single_source_line
from ..keys import SourceEventKey, source_event_key
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import allocate, apply_measured_reserves
from ..reserves.reserve_classifiers import (
    four_beat_leading_dotted_tie_reserve_index,
    four_beat_leading_tied_pickup_reserves,
)
from ..rows.row_signatures import has_single_verse, row_lyric_profiles
from ..shared_measure.slicing import row_barline_indices
from ..streams import first_meter
from .hidden_streams import event_duration_fraction


def repeated_hidden_pickup_releases(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
    *,
    time_sig: str,
) -> tuple[SourceEventKey, ...]:
    """Pin ordinary bar gaps for a matching pair of hidden pickups."""

    if (first_meter(time_sig) != (2, 4) or not row or row[-1].event.code != "|"
            or not single_source_line(row)
            or not has_single_verse(row_lyric_profiles(row, lyric_text_by_event))):
        return ()
    pins = []
    for bar in row_barline_indices(row):
        if bar < 3:
            continue
        hidden, rest, host = (i.event for i in row[bar - 3:bar])
        if (hidden.kind == MusicTokenKind.HIDDEN_REST and not event_duration_fraction(hidden)
                and rest.kind == MusicTokenKind.REST and host.kind == MusicTokenKind.NOTE
                and rest.duration_slashes == host.duration_slashes == 2):
            pins.append(source_event_key(row[bar - 1]))
    return tuple(pins) if len(pins) == 2 else ()


def apply_hidden_pickup_reserves(
    row: list[LayoutEvent],
    lyric_text_by_event: dict[tuple[int, int], tuple[str, ...]],
    *,
    time_sig: str,
    profile: LegacyIntrinsicProfile,
) -> LegacyIntrinsicProfile:
    """Apply all admitted hidden-pickup releases with width invariants."""

    meter = first_meter(time_sig)
    if meter == (2, 4):
        pins = repeated_hidden_pickup_releases(row, lyric_text_by_event, time_sig=time_sig)
        if pins:
            profile = apply_measured_reserves(row, profile, pins, PICKUPS)
        # Keep extra clearance for slides, accidentals and wide lyrics.
        bars = row_barline_indices(row)
        if not bars or bars[-1] + 1 != len(row) or not single_source_line(row):
            return profile
        retain = {}
        for bar in bars[:-1]:
            if bar < 2:
                continue
            rest, host = (item.event for item in row[bar - 2:bar])
            if (rest.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
                    and host.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
                    and host.decorations
                    and not {"zkh", "shy", "xhy"}.intersection(host.decorations)
                    and abs(profile.interval_widths[bar - 1] - 27.0) <= GEOMETRY_EPSILON):
                retain[bar - 1] = 25.2
        if retain:
            return allocate(
                profile.interval_widths, profile.terminal_width, retain=retain,
            ).apply_to(profile)
    elif meter == (4, 4):
        additions = four_beat_leading_tied_pickup_reserves(row, time_sig=time_sig)
        release = sum(additions.values())
        tie = four_beat_leading_dotted_tie_reserve_index(row, time_sig=time_sig)
        if tie is not None:
            additions[tie] = 9.0
        if additions:
            return allocate(
                profile.interval_widths, profile.terminal_width, add=additions, release=release,
            ).apply_to(profile)
    return profile


__all__ = [
    "apply_hidden_pickup_reserves",
    "repeated_hidden_pickup_releases",
]

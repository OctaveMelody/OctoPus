"""Reserve policies for lyric-owned hidden pickup and sentinel phrases."""

from __future__ import annotations

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..dotted.dotted_reserves import leading_dotted_tie, single_source_line
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import allocate
from ..shared_measure.slicing import row_barline_indices
from ..streams import first_meter
from .hidden_streams import event_duration_fraction


def apply_hidden_pickup_reserves(
    row: list[LayoutEvent],
    *,
    time_sig: str,
    profile: LegacyIntrinsicProfile,
    shared: bool = False,
) -> LegacyIntrinsicProfile:
    """Apply all admitted hidden-pickup releases with width invariants."""

    meter = first_meter(time_sig)
    if meter == (2, 4):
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
    elif leading_dotted_tie(row, time_sig):
        if shared or any(item.block for item in row) or not single_source_line(row):
            if len(row_barline_indices(row)) < 4 or event_duration_fraction(row[2].event) != 0.5:
                return profile
        return allocate(
            profile.interval_widths, profile.terminal_width, add={1: 9.0},
        ).apply_to(profile)
    return profile


__all__ = ["apply_hidden_pickup_reserves"]

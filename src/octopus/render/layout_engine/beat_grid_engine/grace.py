"""Compute unscaled grace-marker reservation zones across shared rows."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from octopus.normalization.types import MusicEvent
from octopus.parser.ast import MusicTokenKind
from octopus.render.layout_engine.beat_grid_engine.spacing import duration_fraction
from octopus.render.layout_engine.beat_grid_engine.types import (
    GridEventKey,
    SharedGridRow,
    _ExactGridItem,
    _ExactLine,
)


def _grace_marker_shifts(
    rows: Sequence[SharedGridRow],
    exact_lines: Sequence[_ExactLine],
    event_x_offsets: Mapping[GridEventKey, Fraction],
    event_onsets: Mapping[GridEventKey, Fraction],
    barline_x_offsets: Sequence[Fraction],
) -> tuple[dict[GridEventKey, int], dict[tuple[int, int], int], int, int]:
    """Return post-scale shifts by event and bar, anchor budget and left inset.

    Looking-Back p1/p3 and probes H1/H2/I1: zones add, including cancellation.
    Use projected offsets after meter shifts, preserving row-local beat boundaries.
    """
    if not any(e.grace_reservation for row in rows for e in row.events):
        return {}, {}, 0, 0

    markers: dict[Fraction, _ExactGridItem] = {}
    row_keys: list[list[GridEventKey]] = []
    limits: list[dict[Fraction, Fraction | None]] = []
    for row, line in zip(rows, exact_lines, strict=True):
        keys: list[GridEventKey] = []
        stops: dict[GridEventKey, Fraction | None] = {}
        for measure in line:
            for beat in measure:
                columns = [GridEventKey.for_event(item.event, row.voice_index) for item in beat]
                if not columns:
                    continue
                last = max(event_x_offsets[k] for k in columns)
                for i, item in enumerate(beat):
                    key = columns[i]
                    keys.append(key)
                    # Only a later column in this row's own beat ends the shift.
                    stops[key] = last if i + 1 < len(beat) else None
                    offset = event_x_offsets[key]
                    gap = item.event.grace_reservation
                    host = markers.get(offset)
                    # Largest gap wins, in source order for ties.
                    if gap and (host is None or gap > host.event.grace_reservation):
                        markers[offset] = item
        row_keys.append(keys)
        bounds: dict[Fraction, Fraction | None] = {}
        for key in sorted(keys):
            bounds.setdefault(event_x_offsets[key], stops[key])
        limits.append(bounds)

    event_shifts: dict[GridEventKey, int] = {}
    barline_shifts: dict[tuple[int, int], int] = {}
    first = min(event_x_offsets.values(), default=None)
    reservation_total = left_delta = 0
    for offset, host in sorted(markers.items()):
        gap = host.event.grace_reservation
        if offset == first:
            left_delta = gap
            gap = -gap
        elif offset in limits[0]:
            reservation_total += gap
        for row, keys, bounds in zip(rows, row_keys, limits, strict=True):
            if offset == first:
                # Pay back the inset strictly after the host, only in rows
                # with an onset inside (host onset, host end].
                end = host.onset + duration_fraction(host.event)
                if not any(host.onset < event_onsets[k] <= end for k in keys):
                    continue
                later = [event_x_offsets[k] for k in keys if event_onsets[k] > end]
                if not later:
                    continue
                lower, upper = min(later), None
            elif offset in bounds:
                lower, upper = offset, bounds[offset]
            else:
                continue
            for key in keys:
                x = event_x_offsets[key]
                if x >= lower and (upper is None or x <= upper):
                    event_shifts[key] = event_shifts.get(key, 0) + gap
            bars = sum(e.kind == MusicTokenKind.BARLINE for e in row.events)
            for ordinal, x in enumerate(barline_x_offsets[:bars]):
                if x >= lower and (upper is None or x <= upper):
                    slot = row.voice_index, ordinal
                    barline_shifts[slot] = barline_shifts.get(slot, 0) + gap
    return event_shifts, barline_shifts, reservation_total, left_delta


def grace_expires_in_host_voice(event: MusicEvent) -> bool:
    """Return whether this grace host uses the special host-voice expiry rule."""
    return (
        event.octave < 0
        and event.duration_dots > 0
        and event.duration_slashes == 1
        and any(
            ":slur:" in role and role.endswith(":start")
            for role in event.construct_roles
        )
        and any(
            ":modifier:" in role and role.endswith(":host")
            for role in event.construct_roles
        )
    )


def grace_requires_host_timing(event: MusicEvent) -> bool:
    """Whether a grace reserve depends on tied or host-specific timing.

    Multi-column projection can preserve ordinary independent grace columns,
    but tied and host-expiring reserves need the legacy timeline's detailed
    expiry/payback semantics.
    """
    return bool(event.grace_reservation) and (
        "~" in event.code or grace_expires_in_host_voice(event)
    )

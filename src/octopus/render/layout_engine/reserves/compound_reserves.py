"""Compound-meter beat-boundary reserve adjustments."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..profiles import LegacyIntrinsicProfile


def apply_compound_beat_boundary_reserves(
    row: Sequence[LayoutEvent],
    profile: LegacyIntrinsicProfile,
    *,
    borrows_following_reserve: bool = False,
    keeps_pickup_reserve: bool = False,
) -> LegacyIntrinsicProfile:
    widths = list(profile.interval_widths)
    changes = [i for i, item in enumerate(row[1:-1], 1) if "'p:" in item.event.code]
    if len(changes) >= 2:
        widths[changes[0]] -= 9.0
    if (
        len(row) > 1
        and row[0].event.kind == MusicTokenKind.BARLINE
        and "zkh" in row[1].event.decorations
        and widths
        and widths[0] == 43.2
    ):
        widths[0] -= 9.0
    beat = Fraction(3, 2)
    elapsed = Fraction()
    hook = next((i for i, item in enumerate(row[:-1]) if "zkh" in item.event.decorations), None)
    boundary = None
    for index, item in enumerate(row[:-2]):
        if item.event.kind == MusicTokenKind.BARLINE:
            elapsed = Fraction()
            continue
        elapsed += event_duration_fraction(item.event)
        next_is_barline = row[index + 1].event.kind == MusicTokenKind.BARLINE
        if next_is_barline and item.event.duration_dots and widths[index] == 25.2:
            widths[index] += 9.0
        elif not next_is_barline and elapsed > 0 and elapsed % beat == 0:
            reserve_index = (
                index - 1
                if index > 0
                and item.event.duration_slashes >= 2
                and row[index - 1].event.duration_dots
                else index
            )
            if boundary is None and hook is not None and reserve_index >= hook:
                boundary = reserve_index
            if widths[reserve_index] == 18.0:
                widths[reserve_index] += 9.0
                if (
                    borrows_following_reserve
                    and reserve_index + 1 < len(widths)
                    and widths[reserve_index + 1] == 27.0
                ):
                    widths[reserve_index + 1] -= 9.0

    # A 36-unit beat already includes the hook. Never charge it twice.
    if hook is not None and boundary is not None and widths[boundary] != 36.0:
        for bar in range(hook + 1, len(row)):
            if row[bar].event.kind == MusicTokenKind.BARLINE:
                if not keeps_pickup_reserve or bar > hook + 1:
                    widths[boundary] += 9.0
                    widths[bar - 1] -= 9.0
                break
    return replace(profile, interval_widths=tuple(widths))


__all__ = ["apply_compound_beat_boundary_reserves"]

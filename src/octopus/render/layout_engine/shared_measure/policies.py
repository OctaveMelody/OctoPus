"""Shared-measure reserve arithmetic."""

from __future__ import annotations

from collections.abc import Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..width_partition import is_terminal_non_ykh_reserve_event


def find_punctuation_reserve(
    slices: Sequence[slice],
    target_index: int,
    punctuation_indices_by_row: Sequence[frozenset[int]],
    skip_connector_indices_by_row: Sequence[frozenset[int]],
) -> tuple[int | None, int | None]:
    """Find the punctuation voice and target interval eligible for an 18px reserve."""
    for voice, span in enumerate(slices):
        if span.stop - 1 not in punctuation_indices_by_row[voice]:
            continue
        if voice != target_index:
            target = slices[target_index]
            for index in skip_connector_indices_by_row[target_index]:
                if target.start <= index < target.stop:
                    return voice, index
        return voice, None
    return None, None


def allocate_shared_measure_deficit(
    current_widths: Sequence[float],
    deficit: float,
    *,
    chunk_width: float = 18.0,
) -> list[float]:
    """Allocate a positive deficit from right to left, retaining any residual at the end."""
    replacement = list(current_widths)
    remaining = deficit
    for index in range(len(replacement) - 1, -1, -1):
        addition = min(chunk_width, remaining)
        replacement[index] += addition
        remaining -= addition
        if remaining <= GEOMETRY_EPSILON:
            break
    if remaining > GEOMETRY_EPSILON and replacement:
        replacement[-1] += remaining
    return replacement


def transfer_terminal_cap_excess(
    replacement: Sequence[float],
    current_content: Sequence[LayoutEvent],
    target_content: Sequence[LayoutEvent],
    *,
    raw_terminal_width: float,
) -> list[float]:
    """Move terminal excess into the preceding interval when the terminal is capped."""
    adjusted = list(replacement)
    if (
        len(current_content) == len(target_content) + 1
        and len(adjusted) >= 2
        and is_terminal_non_ykh_reserve_event(current_content[-1].event)
    ):
        terminal_excess = adjusted[-1] - raw_terminal_width
        if terminal_excess > GEOMETRY_EPSILON:
            adjusted[-2] += terminal_excess
            adjusted[-1] = raw_terminal_width
    return adjusted


def release_partial_boundary_reserves(
    replacement: Sequence[float],
    row: Sequence[LayoutEvent],
    *,
    start: int,
    end: int,
) -> list[float]:
    """Move 18px from a dotted interval to its following slashed interval at a barline."""
    adjusted = list(replacement)
    for item_offset, item in enumerate(row[start : end - 1]):
        if (
            item.event.duration_dots
            and not item.event.duration_slashes
            and row[start + item_offset + 1].event.duration_slashes
            and row[start + item_offset + 2].event.kind == MusicTokenKind.BARLINE
            and item_offset + 1 < len(adjusted)
            and adjusted[item_offset] >= 18.0
        ):
            adjusted[item_offset] -= 18.0
            adjusted[item_offset + 1] += 18.0
    return adjusted


__all__ = [
    "allocate_shared_measure_deficit",
    "find_punctuation_reserve",
    "release_partial_boundary_reserves",
    "transfer_terminal_cap_excess",
]

"""Shared-measure reserve arithmetic."""

from __future__ import annotations

from collections.abc import Sequence

from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ...core.layout_widths import INTRINSIC_SHORT_STEP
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


def apply_measure_slack(
    result: Sequence[float],
    current_content: Sequence[LayoutEvent],
    target_content: Sequence[LayoutEvent],
    *,
    raw_terminal_width: float,
    deficit: float | None = None,
    chunk_width: float = INTRINSIC_SHORT_STEP,
) -> list[float]:
    """Release a shared-measure deficit terminal-ward, then cap a reserve-only closer.

    The deficit is absorbed right to left in short-step chunks with the residual
    on the terminal; a non-``ykh`` closer one event longer than the target keeps
    no width beyond its raw terminal width.
    """
    replacement = list(result)
    if deficit is not None:
        remaining = deficit
        for index in range(len(replacement) - 1, -1, -1):
            addition = min(chunk_width, remaining)
            replacement[index] += addition
            remaining -= addition
            if remaining <= GEOMETRY_EPSILON:
                break
        if remaining > GEOMETRY_EPSILON and replacement:
            replacement[-1] += remaining
    if (
        len(current_content) == len(target_content) + 1
        and len(replacement) >= 2
        and is_terminal_non_ykh_reserve_event(current_content[-1].event)
    ):
        terminal_excess = replacement[-1] - raw_terminal_width
        if terminal_excess > GEOMETRY_EPSILON:
            replacement[-2] += terminal_excess
            replacement[-1] = raw_terminal_width
    return replacement


def allocate_shared_measure_deficit(
    current_widths: Sequence[float], deficit: float, *, chunk_width: float = INTRINSIC_SHORT_STEP
) -> list[float]:
    """Use the shared allocator without a terminal closer."""
    return apply_measure_slack(
        current_widths, (), (), raw_terminal_width=0.0, deficit=deficit, chunk_width=chunk_width
    )


def transfer_terminal_cap_excess(
    replacement: Sequence[float],
    current_content: Sequence[LayoutEvent],
    target_content: Sequence[LayoutEvent],
    *,
    raw_terminal_width: float,
) -> list[float]:
    """Apply only the terminal cap, preserving the original keyword interface."""
    return apply_measure_slack(
        replacement, current_content, target_content, raw_terminal_width=raw_terminal_width
    )


__all__ = [
    "allocate_shared_measure_deficit",
    "apply_measure_slack",
    "find_punctuation_reserve",
    "transfer_terminal_cap_excess",
]

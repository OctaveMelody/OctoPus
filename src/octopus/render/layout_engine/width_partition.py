"""Pure width-partition and terminal-reserve classification policies."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from fractions import Fraction
from itertools import accumulate, pairwise

from octopus.normalization.types import MusicEvent

from ...parser.ast import MusicTokenKind
from ..core.layout_types import GEOMETRY_EPSILON


def partition_shared_measure_widths(
    target: Sequence[float],
    current: Sequence[float],
) -> list[float]:
    if not current or len(target) < len(current):
        return list(current)
    prefix = list(accumulate(target, initial=0.0))
    states: dict[tuple[int, int], tuple[float, tuple[float, ...]]] = {(0, 0): (0.0, ())}
    for group_index, expected_width in enumerate(current, start=1):
        for end in range(group_index, len(target) + 1):
            best: tuple[float, tuple[float, ...]] | None = None
            for start in range(group_index - 1, end):
                previous = states.get((group_index - 1, start))
                if previous is None:
                    continue
                width = prefix[end] - prefix[start]
                candidate = (
                    previous[0] + (width - expected_width) ** 2,
                    (*previous[1], width),
                )
                if (
                    best is None
                    or candidate[0] < best[0] - GEOMETRY_EPSILON
                    or (abs(candidate[0] - best[0]) <= GEOMETRY_EPSILON and candidate[1] < best[1])
                ):
                    best = candidate
            if best is not None:
                states[(group_index, end)] = best
    result = states.get((len(current), len(target)))
    return list(result[1]) if result is not None else list(current)


def is_terminal_non_ykh_reserve_event(event: MusicEvent) -> bool:
    """Identify terminal events whose reserve belongs before the final slot."""
    if event.kind == MusicTokenKind.HIDDEN_REST:
        return True
    if "ykh" in event.decorations:
        return False
    return event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE} and (
        ")" in event.code
        or any(
            role.endswith(":end") and (":tie:" in role or ":slur:" in role)
            for role in event.construct_roles
        )
    )


def partition_shared_measure_widths_by_partial_boundaries(
    target_widths: Sequence[float],
    current_widths: Sequence[float],
    target_boundaries: Sequence[Fraction],
    current_boundaries: Sequence[Fraction],
    *,
    prefer_leading_deficit: bool = False,
) -> list[float] | None:
    shared_boundaries = sorted(set(target_boundaries) & set(current_boundaries))
    if (
        len(shared_boundaries) < 2
        or shared_boundaries[0] != 0
        or shared_boundaries[-1] != target_boundaries[-1]
    ):
        return None

    result = list(current_widths)
    for start, end in pairwise(shared_boundaries):
        # The final event can have an onset but no outgoing interval.
        t0, t1 = (bisect_left(target_boundaries, x, hi=len(target_widths)) for x in (start, end))
        c0, c1 = (bisect_left(current_boundaries, x, hi=len(current_widths)) for x in (start, end))
        if t0 == t1:
            continue
        if c0 == c1:
            return None
        replacement = [0.0] * (c1 - c0)
        if t1 - t0 >= c1 - c0:
            for i in range(t0, t1):
                j = bisect_right(current_boundaries, target_boundaries[i]) - 1
                if not c0 <= j < c1:
                    return None
                replacement[j - c0] += target_widths[i]
        if any(value <= 0 for value in replacement):
            replacement = list(current_widths[c0:c1])
            remaining = sum(target_widths[t0:t1]) - sum(replacement)
            if remaining < -GEOMETRY_EPSILON:
                return None
            order = range(len(replacement))
            for i in order if prefer_leading_deficit else reversed(order):
                addition = min(18.0, remaining)
                replacement[i] += addition
                remaining -= addition
                if remaining <= GEOMETRY_EPSILON:
                    break
            if abs(remaining) > GEOMETRY_EPSILON:
                return None
        result[c0:c1] = replacement
    return result


__all__ = [
    "is_terminal_non_ykh_reserve_event",
    "partition_shared_measure_widths",
    "partition_shared_measure_widths_by_partial_boundaries",
]

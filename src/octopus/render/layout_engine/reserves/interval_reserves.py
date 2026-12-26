"""Reserve-allocation operations for horizontal row layout."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from math import fsum, isfinite

from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..dotted.dotted_policy_types import SourceIntervalAdjustment, SourceIntervalRetention
from ..keys import resolve_source_event_key_indices
from ..profiles import LegacyIntrinsicProfile


@dataclass(frozen=True, slots=True)
class ReserveChange:
    """One checked change of interval and terminal ownership."""

    interval_widths: tuple[float, ...]
    terminal_reserve: float
    added_interval_width: float
    released_interval_width: float
    denominator_change: float

    def apply_to(self, profile: LegacyIntrinsicProfile) -> LegacyIntrinsicProfile:
        return replace(profile, interval_widths=self.interval_widths,
                       terminal_width=self.terminal_reserve)


def allocate(
    widths: tuple[float, ...],
    terminal: float = 0.0,
    *,
    add: Mapping[int, float] | None = None,
    retain: Mapping[int, float] | None = None,
    release: float = 0.0,
    increase: float = 0.0,
) -> ReserveChange:
    """Resolve disjoint owners and verify interval and total changes independently."""
    add, retain = add or {}, retain or {}
    if retain.keys() & add.keys():
        raise ValueError("retained and added interval ownership must be disjoint")
    if any(not isfinite(n) or n < 0 for n in (terminal, release, increase)):
        raise ValueError("terminal reserves must be finite and non-negative")
    if release > terminal:
        raise ValueError("release exceeds available non-negative terminal reserve")
    adjusted = list(widths)
    removed = []
    for i, value in retain.items():
        if not 0 <= i < len(widths) or not 0 <= value <= widths[i] + GEOMETRY_EPSILON:
            raise ValueError("invalid retained interval or width")
        removed.append(max(widths[i] - value, 0.0))
        adjusted[i] = value
    for i, value in add.items():
        if not 0 <= i < len(widths) or not isfinite(value) or value < 0:
            raise ValueError("invalid added interval or width")
        adjusted[i] += value
    added, released = fsum(add.values()), fsum(removed)
    remaining = terminal + increase - release
    delta = added + increase - released - release
    if abs(fsum(adjusted) - fsum(widths) - (added - released)) > GEOMETRY_EPSILON:
        raise ValueError("interval reserve allocation is inconsistent")
    observed = fsum((*adjusted, remaining)) - fsum((*widths, terminal))
    if not isfinite(observed) or abs(observed - delta) > GEOMETRY_EPSILON:
        raise ValueError("interval/terminal reserve allocation is inconsistent")
    return ReserveChange(tuple(adjusted), remaining, added, released, delta)


def require_width(widths: tuple[float, ...], available: float) -> None:
    """Check a projected row including the terminal and any fixed gaps."""
    if any(not isfinite(n) or n < 0 for n in (*widths, available)):
        raise ValueError("row widths and reserves must be finite and non-negative")
    residual = available - fsum(widths)
    if abs(residual) > GEOMETRY_EPSILON:
        raise ValueError(f"row width allocation residual is {residual}")


def transfer_terminal_reserve_excess(
    interval_widths: tuple[float, ...], *, raw_terminal_reserve: float, terminal_reserve: float,
) -> ReserveChange:
    excess = raw_terminal_reserve - terminal_reserve
    if excess <= GEOMETRY_EPSILON or not interval_widths:
        return ReserveChange(interval_widths, terminal_reserve, 0.0, 0.0, 0.0)
    before = (*interval_widths, terminal_reserve)
    total = fsum(before)
    require_width(before, total)
    moved = allocate(interval_widths, terminal_reserve,
                     add={len(interval_widths) - 1: excess}, release=excess)
    require_width((*moved.interval_widths, moved.terminal_reserve), total)
    return moved


def alternating_extension_hook_reserve(
    measure_count: int,
    *,
    reserve_width: float = 9.0,
) -> float:
    """Return the denominator reserve for a sustained alternating-extension row.

    A lyricless zkh row that alternates note-plus-three-dash measures keeps
    one hook reserve in the scale denominator; the reference does not
    compress the sustained measures themselves (oracle probes X1-X3b,
    2026-08-31; corpus instance Night-In-The-Desert p3 L96).
    """

    if measure_count < 0:
        raise ValueError("measure_count must be non-negative")
    if reserve_width < 0:
        raise ValueError("reserve_width must be non-negative")
    return reserve_width if measure_count > 0 else 0.0


def cap_interval(widths: tuple[float, ...], index: int, limit: float) -> ReserveChange:
    """A cap leaves smaller intervals and sub-epsilon differences alone."""
    if not 0 <= index < len(widths) or not isfinite(limit) or limit < 0:
        raise ValueError("invalid interval or cap")
    excess = widths[index] - limit
    if excess <= GEOMETRY_EPSILON:
        return ReserveChange(widths, 0.0, 0.0, 0.0, 0.0)
    return allocate(widths, retain={index: widths[index] - excess})


def transfer_to_terminal(
    widths: tuple[float, ...], terminal: float, index: int, amount: float,
) -> ReserveChange:
    if not 0 <= index < len(widths) or not 0 <= amount <= widths[index]:
        raise ValueError("transfer exceeds available interval reserve")
    change = allocate(widths, terminal, retain={index: widths[index] - amount}, increase=amount)
    if abs(change.denominator_change) > GEOMETRY_EPSILON:
        raise ValueError("interval-to-terminal transfer is not conserved")
    return change


def apply_measured_reserves(
    row: list[LayoutEvent],
    profile: LegacyIntrinsicProfile,
    retentions: tuple[SourceIntervalRetention, ...],
    additions: tuple[SourceIntervalAdjustment, ...] = (),
    *,
    label: str,
    expected_delta: float,
    skip_incompatible_widths: bool = False,
) -> LegacyIntrinsicProfile:
    """Resolve stable owners before changing any width, including no-op retentions."""
    owners: tuple[SourceIntervalRetention | SourceIntervalAdjustment, ...]
    owners = (*retentions, *additions)
    indices = resolve_source_event_key_indices(row, tuple(item.event_key for item in owners))
    widths = profile.interval_widths
    retain, add = {}, {}
    for index, item in zip(indices, owners, strict=True):
        # A plain bar-gap pin must preserve measured hook, slide and accidental clearance.
        if isinstance(item, SourceIntervalRetention) and (
            item.expected_width == item.retained_width == 25.2
        ):
            event = row[index].event
            slide = bool({"shy", "xhy"}.intersection(event.decorations))
            extra = 3.6 * (bool(event.accidental) + slide)
            hook = {"zkh", "ykh"}.intersection(event.decorations)
            base = 34.2 if hook else item.expected_width
            if (hook or extra) and abs(widths[index] - base - extra) <= GEOMETRY_EPSILON:
                continue
        if abs(widths[index] - item.expected_width) > GEOMETRY_EPSILON:
            if skip_incompatible_widths:
                return profile
            raise ValueError(f"{label} base width drift for {item.event_key}")
        if isinstance(item, SourceIntervalRetention):
            retain[index] = item.retained_width
        else:
            add[index] = item.delta
    change = allocate(widths, profile.terminal_width, retain=retain, add=add)
    if abs(change.denominator_change - expected_delta) > GEOMETRY_EPSILON:
        raise ValueError(f"{label} denominator delta is inconsistent")
    if change.terminal_reserve != profile.terminal_width or any(
        width != change.interval_widths[i] for i, width in enumerate(widths) if i not in indices
    ):
        raise ValueError(f"{label} changed an unrelated reserve")
    updated = change.apply_to(profile)
    expected = profile.denominator + change.denominator_change
    if abs(updated.denominator - expected) > GEOMETRY_EPSILON:
        raise ValueError(f"{label} final denominator is inconsistent")
    return updated


def allocate_continuation_boundary_reserve(
    interval_widths: tuple[float, ...],
    *,
    boundary_index: int,
    terminal_reserve: float,
    boundary_clearance: float = 14.4,
    terminal_transfer: float = 9.0,
) -> ReserveChange:
    if terminal_transfer > boundary_clearance:
        raise ValueError("terminal transfer exceeds boundary clearance")
    return allocate(
        interval_widths,
        add={boundary_index: boundary_clearance},
        terminal=terminal_reserve,
        release=terminal_transfer,
    )


__all__ = [
    "ReserveChange", "allocate", "allocate_continuation_boundary_reserve",
    "alternating_extension_hook_reserve", "apply_measured_reserves", "cap_interval",
    "require_width", "transfer_terminal_reserve_excess", "transfer_to_terminal",
]

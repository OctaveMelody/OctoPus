"""Reserve-allocation operations for horizontal row layout."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import fsum

from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..dotted.dotted_policy_types import SourceIntervalAdjustment, SourceIntervalRetention
from ..keys import resolve_source_event_key_indices
from ..profiles import RowWidthAllocation


@dataclass(frozen=True, slots=True)
class TerminalReserveTransfer:
    """Result of moving terminal excess into the final projected interval."""

    interval_widths: tuple[float, ...]
    terminal_reserve: float
    transferred_width: float


@dataclass(frozen=True, slots=True)
class IntervalReserveRelease:
    """Result of capping one interval at its non-style retained width."""

    interval_widths: tuple[float, ...]
    released_width: float


@dataclass(frozen=True, slots=True)
class IntervalTerminalReserveAllocation:
    """Result of adding interval reserves while releasing terminal ownership."""

    interval_widths: tuple[float, ...]
    terminal_reserve: float
    added_width_by_index: tuple[tuple[int, float], ...]
    terminal_release: float

    @property
    def added_interval_width(self) -> float:
        return fsum(width for _, width in self.added_width_by_index)

    @property
    def denominator_increase(self) -> float:
        return self.added_interval_width - self.terminal_release


@dataclass(frozen=True, slots=True)
class DottedOnsetReserveAllocation:
    """Result of releasing cross-duration onset reserves and adding terminal ownership."""

    interval_widths: tuple[float, ...]
    terminal_reserve: float
    released_interval_width: float
    added_interval_width: float
    terminal_increase: float

    @property
    def denominator_change(self) -> float:
        return self.added_interval_width + self.terminal_increase - self.released_interval_width


def transfer_terminal_reserve_excess(
    interval_widths: tuple[float, ...],
    *,
    raw_terminal_reserve: float,
    terminal_reserve: float,
) -> TerminalReserveTransfer:
    """Transfer ``raw - visible`` reserve without changing occupied row width."""

    excess = raw_terminal_reserve - terminal_reserve
    if excess <= GEOMETRY_EPSILON or not interval_widths:
        return TerminalReserveTransfer(interval_widths, terminal_reserve, 0.0)

    available_width = fsum((*interval_widths, terminal_reserve))
    RowWidthAllocation(interval_widths, terminal_reserve, 0.0, available_width).require_conserved()
    adjusted = (*interval_widths[:-1], interval_widths[-1] + excess)
    remaining = terminal_reserve - excess
    RowWidthAllocation(adjusted, remaining, 0.0, available_width).require_conserved()
    return TerminalReserveTransfer(adjusted, remaining, excess)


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


def release_interval_reserve_excess(
    interval_widths: tuple[float, ...],
    *,
    interval_index: int,
    retained_width: float,
) -> IntervalReserveRelease:
    """Release an interval's excess above a structurally retained width."""

    if not 0 <= interval_index < len(interval_widths):
        raise ValueError("interval_index must identify an interval")
    if retained_width < 0:
        raise ValueError("retained_width must be non-negative")
    released_width = max(interval_widths[interval_index] - retained_width, 0.0)
    if released_width <= GEOMETRY_EPSILON:
        return IntervalReserveRelease(interval_widths, 0.0)
    adjusted = list(interval_widths)
    adjusted[interval_index] -= released_width
    before = fsum(interval_widths)
    after = fsum(adjusted)
    if abs((before - after) - released_width) > GEOMETRY_EPSILON:
        raise ValueError("interval reserve release is inconsistent")
    return IntervalReserveRelease(tuple(adjusted), released_width)


def add_interval_reserve(
    interval_widths: tuple[float, ...],
    *,
    interval_index: int,
    added_width: float,
) -> IntervalTerminalReserveAllocation:
    """Add one structurally owned interval reserve and verify its denominator delta."""

    return add_interval_reserves(
        interval_widths,
        added_width_by_index={interval_index: added_width},
    )


def add_interval_reserves(
    interval_widths: tuple[float, ...],
    *,
    added_width_by_index: Mapping[int, float],
) -> IntervalTerminalReserveAllocation:
    """Add structurally owned reserves and verify their total denominator delta."""

    return allocate_interval_reserves_with_terminal_release(
        interval_widths,
        added_width_by_index=added_width_by_index,
        terminal_reserve=0.0,
        terminal_release=0.0,
    )


def allocate_interval_reserves_with_terminal_release(
    interval_widths: tuple[float, ...],
    *,
    added_width_by_index: Mapping[int, float],
    terminal_reserve: float,
    terminal_release: float,
) -> IntervalTerminalReserveAllocation:
    """Apply indexed additions and a release, checking their independent and combined totals."""
    if min(terminal_reserve, terminal_release) < 0:
        raise ValueError("terminal reserves must be non-negative")
    if terminal_release > terminal_reserve:
        raise ValueError("terminal release exceeds the terminal reserve")
    adjusted = list(interval_widths)
    additions = tuple(sorted(added_width_by_index.items()))
    for index, width in additions:
        if not 0 <= index < len(adjusted) or width < 0:
            raise ValueError("addition must identify an interval and be non-negative")
        adjusted[index] += width
    remaining = terminal_reserve - terminal_release
    change = IntervalTerminalReserveAllocation(
        tuple(adjusted), remaining, additions, terminal_release
    )
    if abs(fsum(adjusted) - fsum(interval_widths) - change.added_interval_width) > GEOMETRY_EPSILON:
        raise ValueError("interval reserve addition is inconsistent")
    delta = fsum((*adjusted, remaining)) - fsum((*interval_widths, terminal_reserve))
    if abs(delta - change.denominator_increase) > GEOMETRY_EPSILON:
        raise ValueError("interval/terminal reserve allocation is inconsistent")
    return change


def transfer_interval_reserve_to_terminal(
    interval_widths: tuple[float, ...],
    *,
    interval_index: int,
    terminal_reserve: float,
    transfer_width: float,
) -> TerminalReserveTransfer:
    """Move width to the terminal without changing the total."""
    if not 0 <= interval_index < len(interval_widths):
        raise ValueError("interval_index must identify an interval")
    if (
        min(terminal_reserve, transfer_width) < 0
        or transfer_width > interval_widths[interval_index]
    ):
        raise ValueError("transfer exceeds available reserves")
    adjusted = list(interval_widths)
    adjusted[interval_index] -= transfer_width
    remaining = terminal_reserve + transfer_width
    if (
        abs(fsum((*adjusted, remaining)) - fsum((*interval_widths, terminal_reserve)))
        > GEOMETRY_EPSILON
    ):
        raise ValueError("interval-to-terminal transfer is not conserved")
    return TerminalReserveTransfer(tuple(adjusted), remaining, transfer_width)


def transfer_terminal_reserve_to_interval(
    interval_widths: tuple[float, ...],
    *,
    interval_index: int,
    terminal_reserve: float,
    transfer_width: float,
) -> TerminalReserveTransfer:
    """Transfer the same width out of the terminal and into the owned interval."""
    result = allocate_interval_reserves_with_terminal_release(
        interval_widths,
        added_width_by_index={interval_index: transfer_width},
        terminal_reserve=terminal_reserve,
        terminal_release=transfer_width,
    )
    return TerminalReserveTransfer(result.interval_widths, result.terminal_reserve, transfer_width)


def allocate_dotted_onset_reserves(
    interval_widths: tuple[float, ...],
    *,
    retained_width_by_index: Mapping[int, float],
    added_width_by_index: Mapping[int, float],
    terminal_reserve: float,
    terminal_increase: float,
) -> DottedOnsetReserveAllocation:
    """Apply an exact dotted-grid reserve allocation and verify its denominator delta."""

    if set(retained_width_by_index) & set(added_width_by_index):
        raise ValueError("retained and added interval ownership must be disjoint")
    if min(terminal_reserve, terminal_increase) < 0:
        raise ValueError("terminal reserves must be non-negative")
    adjusted = list(interval_widths)
    released_widths: list[float] = []
    for index, retained_width in retained_width_by_index.items():
        if not 0 <= index < len(adjusted):
            raise ValueError("retained index must identify an interval")
        if retained_width < 0 or retained_width > adjusted[index] + GEOMETRY_EPSILON:
            raise ValueError("retained width must not exceed its interval")
        released_widths.append(max(adjusted[index] - retained_width, 0.0))
        adjusted[index] = retained_width
    additions: list[float] = []
    for index, added_width in added_width_by_index.items():
        if not 0 <= index < len(adjusted):
            raise ValueError("added index must identify an interval")
        if added_width < 0:
            raise ValueError("added width must be non-negative")
        adjusted[index] += added_width
        additions.append(added_width)

    allocation = DottedOnsetReserveAllocation(
        interval_widths=tuple(adjusted),
        terminal_reserve=terminal_reserve + terminal_increase,
        released_interval_width=fsum(released_widths),
        added_interval_width=fsum(additions),
        terminal_increase=terminal_increase,
    )
    before = fsum((*interval_widths, terminal_reserve))
    after = fsum((*allocation.interval_widths, allocation.terminal_reserve))
    if abs((after - before) - allocation.denominator_change) > GEOMETRY_EPSILON:
        raise ValueError("dotted onset reserve allocation is inconsistent")
    return allocation


def apply_measured_reserves(
    row: list[LayoutEvent],
    widths: tuple[float, ...],
    terminal: float,
    retentions: tuple[SourceIntervalRetention | SourceIntervalAdjustment, ...],
    additions: tuple[SourceIntervalAdjustment, ...],
    *,
    label: str,
) -> DottedOnsetReserveAllocation:
    """Resolve all owners once and check their base widths before any mutation."""
    owners = (*retentions, *additions)
    indices = resolve_source_event_key_indices(row, tuple(item.event_key for item in owners))
    for index, item in zip(indices, owners, strict=True):
        actual = widths[index]
        if abs(actual - item.expected_width) > GEOMETRY_EPSILON:
            raise ValueError(
                f"{label} base width drift for {item.event_key}: "
                f"expected {item.expected_width}, actual {actual}"
            )
    split = len(retentions)
    change = allocate_dotted_onset_reserves(
        widths,
        retained_width_by_index={
            index: item.retained_width
            if isinstance(item, SourceIntervalRetention)
            else item.adjusted_width
            for index, item in zip(indices[:split], retentions, strict=True)
        },
        added_width_by_index={
            index: item.delta for index, item in zip(indices[split:], additions, strict=True)
        },
        terminal_reserve=terminal,
        terminal_increase=0.0,
    )
    action = "release" if not additions else "reserve"
    if change.terminal_reserve != terminal:
        raise ValueError(f"{label} {action} changed terminal ownership")
    if any(
        width != change.interval_widths[i] for i, width in enumerate(widths) if i not in indices
    ):
        raise ValueError(f"{label} {action} changed an unrelated interval")
    return change


def allocate_terminal_cadence_reserve(
    interval_widths: tuple[float, ...],
    *,
    interval_index: int,
    terminal_reserve: float,
    interval_increase: float,
    terminal_release: float,
) -> IntervalTerminalReserveAllocation:
    return allocate_interval_reserves_with_terminal_release(
        interval_widths,
        added_width_by_index={interval_index: interval_increase},
        terminal_reserve=terminal_reserve,
        terminal_release=terminal_release,
    )


def allocate_continuation_boundary_reserve(
    interval_widths: tuple[float, ...],
    *,
    boundary_index: int,
    terminal_reserve: float,
    boundary_clearance: float = 14.4,
    terminal_transfer: float = 9.0,
) -> IntervalTerminalReserveAllocation:
    if terminal_transfer > boundary_clearance:
        raise ValueError("terminal transfer exceeds boundary clearance")
    return allocate_interval_reserves_with_terminal_release(
        interval_widths,
        added_width_by_index={boundary_index: boundary_clearance},
        terminal_reserve=terminal_reserve,
        terminal_release=terminal_transfer,
    )


__all__ = [
    "apply_measured_reserves",
    "DottedOnsetReserveAllocation",
    "IntervalReserveRelease",
    "IntervalTerminalReserveAllocation",
    "TerminalReserveTransfer",
    "add_interval_reserve",
    "add_interval_reserves",
    "allocate_interval_reserves_with_terminal_release",
    "allocate_continuation_boundary_reserve",
    "allocate_dotted_onset_reserves",
    "allocate_terminal_cadence_reserve",
    "alternating_extension_hook_reserve",
    "release_interval_reserve_excess",
    "transfer_terminal_reserve_excess",
    "transfer_interval_reserve_to_terminal",
    "transfer_terminal_reserve_to_interval",
]

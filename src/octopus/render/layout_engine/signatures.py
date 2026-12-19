"""Reusable semantic signatures for source-derived layout classifiers."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from fractions import Fraction

from ...parser.ast import MusicTokenKind
from ..core.layout_types import LayoutEvent
from .hidden.hidden_streams import event_duration_fraction


def measure_durations(
    row: Sequence[LayoutEvent], *, ignore_dsb_placeholders: bool = False
) -> tuple[Fraction, ...]:
    """Return exact accumulated durations for each completed measure."""

    durations: list[Fraction] = []
    elapsed = Fraction()
    for item in row:
        if ignore_dsb_placeholders and item.block == "dsb-placeholder":
            continue
        if item.event.kind == MusicTokenKind.BARLINE:
            durations.append(elapsed)
            elapsed = Fraction()
        else:
            elapsed += event_duration_fraction(item.event)
    return tuple(durations)


def terminal_signature(row: Sequence[LayoutEvent]) -> tuple[tuple[object, ...], ...]:
    """Return the exact event-shape signature after the final completed barline."""

    final_start = (
        max(
            index
            for index, item in enumerate(row[:-1])
            if item.event.kind == MusicTokenKind.BARLINE
        )
        + 1
    )
    return tuple(event_signature(item) for item in row[final_start:-1])


def event_signature(item: LayoutEvent) -> tuple[object, ...]:
    """Return the legacy compatibility shape used by measured classifiers."""

    return (
        item.event.kind,
        event_duration_fraction(item.event),
        item.event.duration_dots,
        item.event.duration_slashes,
        item.event.code.count("("),
        item.event.code.count(")"),
    )


def grid_event_signature(item: LayoutEvent) -> tuple[object, ...]:
    """Return the established pitch-aware grid signature."""

    event = item.event
    return (
        *event_signature(item),
        event.pitch,
        event.accidental,
        event.octave,
        event.attached_to_previous,
    )


def _normalized_construct_role(role: str) -> str:
    for semantic_kind in ("tie", "slur", "modifier"):
        marker = f":{semantic_kind}:"
        if marker in role:
            return f"{semantic_kind}:{role.rsplit(':', 1)[-1]}"
    return role


def construct_role_signature(item: LayoutEvent) -> tuple[str, ...]:
    """Return construct roles without source-generated construct identifiers."""

    return tuple(_normalized_construct_role(role) for role in item.event.construct_roles)


def duration_boundaries(durations: Iterable[Fraction | None]) -> tuple[Fraction, ...] | None:
    """Build a strictly increasing timeline, starting at zero."""
    boundaries = [Fraction()]
    for duration in durations:
        if duration is None or duration <= 0:
            return None
        boundaries.append(boundaries[-1] + duration)
    return tuple(boundaries)


def measure_duration_boundaries(row: Sequence[LayoutEvent]) -> tuple[Fraction, ...] | None:
    return duration_boundaries(
        event_duration_fraction(i.event) for i in row if i.event.kind != MusicTokenKind.BARLINE
    )


__all__ = [
    "construct_role_signature",
    "event_signature",
    "grid_event_signature",
    "duration_boundaries",
    "measure_duration_boundaries",
    "measure_durations",
    "terminal_signature",
]

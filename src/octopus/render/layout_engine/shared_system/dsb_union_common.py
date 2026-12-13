"""Beat-onset columns for trailing DSB blocks and hidden-row measure grouping.

After the gap reserves, dsb_continuation_widths tries the trailing grid first.
The multi-block grid splits rows into measures separately and checks the hook
anchor before projection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction

_INTEGER_STEP = 27.0
_SUBSTEP = 18.0
_ACCIDENTAL_UNIT = 3.6
_DOT_SPAN_EXTRA = 9.0
_STEP_OUT_BY_DURATION = {Fraction(3, 4): 27.0, Fraction(3, 2): 36.0}
_TERMINAL_GAP = 25.2
_LEADING_GAP = 25.2
_DSB_ZONE_GAP = 39.6
_DENOMINATOR_EXTRA = 18.0

_CHAIN_KINDS = frozenset(
    {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE, MusicTokenKind.REST}
)
_PLACED_KINDS = _CHAIN_KINDS | frozenset({MusicTokenKind.EXTENSION})


def _zone_columns(
    rows: list[list[LayoutEvent]],
    segments: list[list[list[int]]],
    ordinal: int,
) -> dict[Fraction, list[tuple[int, int, LayoutEvent]]] | None:
    """Index one zone by exact beat, preserving each row and source event index."""
    placed: dict[Fraction, list[tuple[int, int, LayoutEvent]]] = {}
    totals: set[Fraction] = set()
    for voice, row in enumerate(rows):
        indices = segments[voice][ordinal]
        if not indices:
            return None
        beat = Fraction()
        for index in indices:
            item = row[index]
            if item.event.kind not in _PLACED_KINDS:
                return None
            placed.setdefault(beat, []).append((voice, index, item))
            beat += event_duration_fraction(item.event)
        totals.add(beat)
    # Every beat needs a non-extension owner and all rows must finish together.
    if len(totals) != 1 or any(
        not any(item.event.kind in _CHAIN_KINDS for _, _, item in column)
        for column in placed.values()
    ):
        return None
    return placed or None


@dataclass(slots=True)
class OnsetMaxTracker:
    """Per-onset max accumulator for the DSB union column grid.

    In the trailing width pass, each onset's note
    candidates are recorded with their direct/binding flags, and the three
    maxima plus the candidate list feed the column decision.
    """

    candidates: list[float] = field(default_factory=list)
    direct_max: float | None = None
    bound_max: float | None = None
    non_direct_max: float | None = None

    def note(self, candidate: float, *, direct: bool = False, binding: bool = False) -> None:
        self.candidates.append(candidate)
        if direct:
            self.direct_max = (
                candidate if self.direct_max is None else max(self.direct_max, candidate)
            )
        else:
            self.non_direct_max = (
                candidate
                if self.non_direct_max is None
                else max(self.non_direct_max, candidate)
            )
        if binding:
            self.bound_max = candidate if self.bound_max is None else max(self.bound_max, candidate)


def _base_step(onset: Fraction) -> float:
    return _INTEGER_STEP if onset.denominator == 1 else _SUBSTEP


def _is_pair(code: str | None) -> bool:
    return code is not None and ("(" in code or ")" in code)


def _measure_groups(items: list[LayoutEvent]) -> list[list[LayoutEvent]]:
    groups: list[list[LayoutEvent]] = []
    current: list[LayoutEvent] = []
    for item in items:
        current.append(item)
        if item.event.kind == MusicTokenKind.BARLINE:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _ceiling_slot_after(slots: list[float], previous_x: float, ideal: float) -> float:
    """Return the first column at or after the row's own ideal position.

    Rows never fall behind their sequential chain: an event whose ideal lies
    between two shared columns takes the next column up (oracle-verified
    2026-08-25 on As-Wished p2 zone Q3 b3, ideal 135 taking column 153,
    and p1 m19 Q4 b3.5, ideal 153 taking column 153 below the shared 180).
    """
    for slot in slots:
        if slot >= ideal - GEOMETRY_EPSILON and slot > previous_x - GEOMETRY_EPSILON:
            return slot
    return slots[-1]


__all__ = [
    "_ACCIDENTAL_UNIT",
    "_CHAIN_KINDS",
    "_DENOMINATOR_EXTRA",
    "_DOT_SPAN_EXTRA",
    "_DSB_ZONE_GAP",
    "_INTEGER_STEP",
    "_LEADING_GAP",
    "_PLACED_KINDS",
    "_STEP_OUT_BY_DURATION",
    "_SUBSTEP",
    "_TERMINAL_GAP",
    "_base_step",
    "_ceiling_slot_after",
    "_is_pair",
    "_measure_groups",
]

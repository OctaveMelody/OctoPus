"""Reserve DSB brace gaps after sustain and ending clearances.

The two synchronized lower owners transfer width across their common anchor.
Other rows pay only the extra gap beyond existing reserves, offset in the
denominator to keep the shared scale unchanged. Inline BZ has no brace.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import measure_barline_indices
from ..shared_measure.slicing import row_barline_indices as _barline_event_indices

# Reconciled widths use legacy intrinsic units (one underlined step = 18.0).
# Reference targets in grid units (underlined step = 25) converted at 18/25.
DSB_BLOCK_START_AFTER_GAP = 39.6  # 55 grid units
DSB_BLOCK_END_BEFORE_GAP = 43.2  # 60 grid units
DSB_PAIR_EXIT_STEP = 30.6  # 42.5 grid units
DSB_INLINE_CLOSE_BEFORE_GAP = 39.6  # 55 grid units
TWO_OWNER_DSB_PRE_ANCHOR_TRANSFER = 9.0
TWO_OWNER_DSB_POST_ANCHOR_RESERVE = 14.4


@dataclass(frozen=True, slots=True)
class TwoOwnerTrailingDsbTopology:
    """The verified lower-row, same-anchor trailing-DSB topology."""

    anchor_index: int
    anchor_ordinal: int
    owner_indices: tuple[int, int]


def two_owner_trailing_dsb_topology(
    rows: list[list[LayoutEvent]],
) -> TwoOwnerTrailingDsbTopology | None:
    """Only the lower two rows share the third anchor and both generated closing bars."""
    return _two_owners(rows, [_barline_event_indices(row) for row in rows])


def _two_owners(
    rows: list[list[LayoutEvent]], bars: list[list[int]]
) -> TwoOwnerTrailingDsbTopology | None:
    if len(rows) != 4 or not all(rows) or len({row[0].x for row in rows}) != 1:
        return None
    for v, (row, indices) in enumerate(zip(rows, bars, strict=True)):
        if len(indices) != 5:
            return None
        anchors = [i for i in indices if "&dsb_a" in (row[i].event.code or "")]
        if anchors != ([indices[2]] if v >= 2 else []):
            return None
        if v >= 2 and (
            indices[-1] != len(row) - 1 or any(row[i].block != "dsb-tail" for i in indices[3:])
        ):
            return None
    if bars[2][2] != bars[3][2]:
        return None
    return TwoOwnerTrailingDsbTopology(bars[2][2], 2, (2, 3))


def apply_two_owner_trailing_dsb_widths(
    rows: list[list[LayoutEvent]],
    reconciled_widths: list[tuple[float, ...]],
) -> list[tuple[float, ...]] | None:
    return _transfer(rows, measure_barline_indices(rows), reconciled_widths)


def _transfer(
    rows: list[list[LayoutEvent]], bars: list[list[int]], widths: list[tuple[float, ...]]
) -> list[tuple[float, ...]] | None:
    topology = _two_owners(rows, bars)
    if topology is None or len(widths) != len(rows):
        return None
    pitched_or_rest = {
        MusicTokenKind.NOTE,
        MusicTokenKind.REST,
        MusicTokenKind.RHYTHM_NOTE,
        MusicTokenKind.HIDDEN_REST,
    }
    adjusted = [list(w) for w in widths]
    for row, indices, steps in zip(rows, bars, adjusted, strict=True):
        anchor = indices[topology.anchor_ordinal]
        source = anchor - 1 - int(row[anchor - 1].event.kind in pitched_or_rest)
        if anchor >= len(steps):
            return None
        steps[source] -= TWO_OWNER_DSB_PRE_ANCHOR_TRANSFER
        steps[anchor] += TWO_OWNER_DSB_POST_ANCHOR_RESERVE
    return [tuple(w) for w in adjusted]


def _dsb_structure(
    rows: list[list[LayoutEvent]], bars: list[list[int]]
) -> tuple[int | None, int | None, list[int]]:
    """Conflicting spans disable block reserves but retain all inline closes."""
    blocks: set[tuple[int, int]] = set()
    inline = []
    for row, indices in zip(rows, bars, strict=True):
        for start, i in enumerate(indices):
            if "&dsb_a" not in (row[i].event.code or ""):
                continue
            end = start
            while end + 1 < len(indices) and row[indices[end + 1]].block == "dsb-tail":
                end += 1
            if end > start + 1:
                blocks.add((start, end))
            elif end > start:
                inline.append(end)
    return (*blocks.pop(), inline) if len(blocks) == 1 else (None, None, inline)


def _widen(steps: list[float], i: int, minimum: float) -> float:
    before = steps[i]
    steps[i] = max(before, minimum)
    return steps[i] - before


def apply_dsb_gap_reserves(
    rows: list[list[LayoutEvent]],
    reconciled_widths: list[tuple[float, ...]],
    profiles: list[LegacyIntrinsicProfile],
    *,
    four_beat_refinement_owned: bool = False,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    """Keep the four-beat refinement aligned to its separately placed ghost overlay."""
    if four_beat_refinement_owned:
        return profiles, reconciled_widths
    bars = measure_barline_indices(rows)
    paired = _transfer(rows, bars, reconciled_widths)
    if paired is not None:
        return profiles, paired
    start, end, inline = _dsb_structure(rows, bars)
    if start is None and not inline:
        return profiles, reconciled_widths
    adjusted_profiles = list(profiles)
    adjusted_widths = [list(w) for w in reconciled_widths]
    for row_index, (row, indices, widths) in enumerate(
        zip(rows, bars, adjusted_widths, strict=True)
    ):
        delta = 0.0
        if start is not None and start < len(indices) and indices[start] < len(widths):
            delta += _widen(widths, indices[start], DSB_BLOCK_START_AFTER_GAP)
        if end is not None and end < len(indices) and 2 <= indices[end] - 1 < len(widths):
            delta += _widen(widths, indices[end] - 1, DSB_BLOCK_END_BEFORE_GAP)
            step = _first_pair_exit_step(row, indices, indices[end])
            if step is not None and step < len(widths):
                delta += _widen(widths, step, DSB_PAIR_EXIT_STEP)
        for ordinal in inline:
            if ordinal < len(indices) and 1 <= indices[ordinal] - 1 < len(widths):
                delta += _widen(widths, indices[ordinal] - 1, DSB_INLINE_CLOSE_BEFORE_GAP)
        if delta > 0.0:
            adjusted_profiles[row_index] = replace(
                profiles[row_index],
                denominator_adjustment=profiles[row_index].denominator_adjustment - delta,
            )
    return adjusted_profiles, [tuple(widths) for widths in adjusted_widths]


def _first_pair_exit_step(
    row: list[LayoutEvent],
    barlines: list[int],
    closer: int,
) -> int | None:
    """Index of the step leaving the first closed parenthetical pair.

    Only the narrow shape observed in the reference is matched: a note whose
    code ends with ``)`` followed by another note inside the block-end
    measure. The returned index addresses the reconciled width between those
    two events.
    """
    position = barlines.index(closer)
    if position == 0:
        return None
    start = barlines[position - 1] + 1
    for index in range(start, closer):
        item = row[index]
        previous = row[index - 1]
        if (
            item.event.kind == MusicTokenKind.NOTE
            and previous.event.kind == MusicTokenKind.NOTE
            and (previous.event.code or "").endswith(")")
        ):
            return index - 1
    return None


__all__ = [
    "TWO_OWNER_DSB_POST_ANCHOR_RESERVE",
    "TWO_OWNER_DSB_PRE_ANCHOR_TRANSFER",
    "TwoOwnerTrailingDsbTopology",
    "apply_dsb_gap_reserves",
    "apply_two_owner_trailing_dsb_widths",
    "two_owner_trailing_dsb_topology",
]

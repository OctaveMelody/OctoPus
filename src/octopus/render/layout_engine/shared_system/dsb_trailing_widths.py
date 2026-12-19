"""Trailing DSB block systems on the union note-group column grid.

A trailing system carries a ``{dsb}`` block that runs from its anchor to the
row's final barline; the visible rows are laid on the shared beat-onset
columns decoded from the oracle (2026-08-25, As-Wished - Choir p1/p2).
"""

from __future__ import annotations

from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent, MusicEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..shared_measure.slicing import measure_barline_indices
from .dsb_union_common import (
    _ACCIDENTAL_UNIT,
    _CHAIN_KINDS,
    _DOT_SPAN_EXTRA,
    _DSB_ZONE_GAP,
    _LEADING_GAP,
    _PLACED_KINDS,
    _STEP_OUT_BY_DURATION,
    _base_step,
    _ceiling_slot_after,
    _is_pair,
    _zone_columns,
)


def dsb_continuation_context(
    rows: list[list[LayoutEvent]],
) -> tuple[int, int] | None:
    """Only a four-beat opening and a complete tail of at least two bars qualify."""
    if len(rows) < 2:
        return None
    owner = next(
        (i for i, row in enumerate(rows) if any("&dsb_a" in (e.event.code or "") for e in row)),
        None,
    )
    if owner is None:
        return None
    bars = measure_barline_indices(rows)
    row = rows[owner]
    anchor = next(
        (n for n, i in enumerate(bars[owner]) if "&dsb_a" in (row[i].event.code or "")), None
    )
    if anchor is None:
        return None
    tail = bars[owner][anchor + 1 :]
    if len(tail) < 2 or tail[-1] != len(row) - 1 or any(row[i].block != "dsb-tail" for i in tail):
        return None
    placed = _PLACED_KINDS | {MusicTokenKind.HIDDEN_REST}
    if not any(e.event.kind in placed for e in row[bars[owner][anchor] + 1 :]):
        return None
    for voice, indices in zip(rows, bars, strict=True):
        if len(indices) != len(bars[owner]) or voice[0].event.kind not in _PLACED_KINDS:
            return None
        # Here each extension holds the preceding note for one additional beat.
        beats = sum(
            1 if e.event.kind == MusicTokenKind.EXTENSION else event_duration_fraction(e.event)
            for e in voice[: indices[0]]
            if e.event.kind in _PLACED_KINDS
        )
        if beats != 4:
            return None
    return owner, anchor


def _model_segment(
    rows: list[list[LayoutEvent]],
    segments_by_row: list[list[list[int]]],
    ordinal: int,
    block_zone: int,
    assigned: dict[tuple[int, int], float],
) -> tuple[float, float] | None:
    """Resolve shared columns, then place each voice against its own chain and binding floor."""
    groups = _zone_columns(rows, segments_by_row, ordinal)
    if not groups:
        return None
    beats = sorted(groups)
    first = beats[0]
    columns: dict[Fraction, float] = {}
    strong: set[Fraction] = set()
    # Last rendered x can differ from the column that seeds the next ideal.
    cursor: dict[int, tuple[float, Fraction, Fraction]] = {}
    debt: set[int] = set()
    spans: list[tuple[Fraction, Fraction]] = []
    column, previous_strong = 0.0, False
    for beat in beats:
        placed = groups[beat]
        plain = column
        direct = float("-inf")
        bound = column if previous_strong else float("-inf")
        regular = False
        markers = {v for v, _, e in placed if e.event.kind in _CHAIN_KINDS}
        ideals: dict[tuple[int, int], float] = {}
        continuations: set[tuple[int, int]] = set()
        for voice, index, item in placed:
            if voice not in cursor:
                direct = max(direct, 0.0)
                regular |= item.event.kind in _CHAIN_KINDS
                continue
            _, start, duration = cursor[voice]
            dotted = duration in _STEP_OUT_BY_DURATION and start + duration == beat
            if dotted and item.event.kind in _CHAIN_KINDS:
                ideal = columns[start] + _STEP_OUT_BY_DURATION[duration]
                continuations.add((voice, index))
                direct = max(direct, ideal)
            else:
                regular |= item.event.kind in _CHAIN_KINDS
                ideal = columns[start] + _gap_step(start, beat, beats, item.event, voice in debt)
                if (
                    item.event.accidental is not None
                    or _is_pair(item.event.code)
                    or (voice in debt and beat.denominator == 1)
                ):
                    direct = max(direct, ideal)
                else:
                    plain = max(plain, ideal)
                    if start in strong:
                        bound = max(bound, ideal)
            ideals[voice, index] = ideal
        for start, duration in spans:
            if start < beat < start + duration and (duration != Fraction(3, 4) or regular):
                base = sum(_base_step(t) for t in beats if start < t <= beat)
                direct = max(direct, columns[start] + base + _DOT_SPAN_EXTRA)
        bound = max(bound, direct)
        column = columns[beat] = max(plain, direct)
        # A plain step tying a structural proposal leaves the column unbound next time.
        previous_strong = direct > plain + GEOMETRY_EPSILON
        if previous_strong:
            strong.add(beat)

        for voice, index, item in placed:
            event = item.event
            x = column
            if voice in cursor and event.kind in _CHAIN_KINDS and not _is_pair(event.code):
                last_x, start, _ = cursor[voice]
                if start == beat and last_x == column:
                    # A zero-duration predecessor updated this voice within the same column.
                    x = max(bound, column + _gap_step(start, beat, beats, event, voice in debt))
                elif start != beat and (voice, index) in continuations:
                    if markers - {voice}:
                        x = _ceiling_slot_after(
                            list(columns.values()), last_x, ideals[voice, index]
                        )
                elif last_x == columns[start]:
                    x = max(ideals[voice, index], bound)
            assigned[voice, index] = x
            duration = event_duration_fraction(event)
            cursor[voice] = x, beat, duration
            if event.accidental is not None:
                debt.add(voice)
            elif beat.denominator == 1:
                debt.discard(voice)
            if beat != first and event.kind in _CHAIN_KINDS and duration in _STEP_OUT_BY_DURATION:
                # Dotted quarters cannot project past a subdivision before the next whole beat.
                if duration != Fraction(3, 2) or not any(beat < t < int(beat) + 1 for t in beats):
                    spans.append((beat, duration))
    gap = 0.0
    if ordinal:
        gap = _DSB_ZONE_GAP if ordinal == block_zone else _LEADING_GAP
        if any(
            e.event.accidental is not None and e.event.kind in _CHAIN_KINDS
            for _, _, e in groups[first]
        ):
            gap += _ACCIDENTAL_UNIT
    return column, gap


def _gap_step(
    previous_onset: Fraction,
    onset: Fraction,
    union_onsets: list[Fraction],
    event: MusicEvent,
    accidental_debt: bool,
) -> float:
    # Skipped subdivisions finer than half a beat do not extend the chain.
    step = _base_step(onset) + sum(
        _base_step(u) for u in union_onsets if previous_onset < u < onset and u.denominator <= 2
    )
    if event.accidental is not None:
        step += _ACCIDENTAL_UNIT
    if accidental_debt and onset.denominator == 1:
        step += _ACCIDENTAL_UNIT
    return step


__all__ = ["_model_segment", "dsb_continuation_context"]

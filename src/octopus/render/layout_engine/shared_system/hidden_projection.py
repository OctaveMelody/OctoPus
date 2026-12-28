"""Project hidden DSB rows against the final visible shared-system grid."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from itertools import groupby

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ...core.layout_widths import INTRINSIC_BAR_GAP
from ..hidden.hidden_streams import bind_onsets, hidden_dsb_stream_groups, rhythm, shift_groups
from ..intrinsic.builder import build_legacy_intrinsic_profile
from ..streams import dsb_stream_beat_unit, first_meter
from .dsb_union_common import _measure_groups
from .projection import SharedProjectionPlan

_BAR = MusicTokenKind.BARLINE
_ACCIDENTAL = 3.6
_LEAD = INTRINSIC_BAR_GAP
_Row = list[LayoutEvent]


def reproject_hidden_dsb_events(
    hidden_events: Iterable[LayoutEvent], plans: Mapping[tuple[int, int], SharedProjectionPlan]
) -> None:
    """Place hidden blocks by voice and row, updating X and onset metadata."""
    grouped: dict[tuple[tuple[str, ...], int, int], _Row] = defaultdict(list)
    for item in hidden_events:
        if item.block in {"dsb-hidden", "dsb-hidden-tail"} and (item.voice, item.line) in plans:
            ids = tuple(c for c in item.event.construct_ids if ":block:" in c)
            grouped[ids or (item.block,), item.voice, item.line].append(item)
    for (_, voice, line), items in grouped.items():
        plan = plans[voice, line]
        row = next(
            (r for r in plan.request.rows if r and (r[0].voice, r[0].line) == (voice, line)), None
        )
        if not row or _project_shadow(plan, items):
            continue
        if plan.request.policy.uses_four_beat_refinement_grid and not plan.dsb_union_grid:
            # Refining the visible grid alone must leave the intrinsic overlay intact.
            continue
        ordered = sorted(items, key=lambda i: (i.slot, i.x, i.event.index))
        if _project_matching_rhythm(plan, ordered, row):
            continue
        targets = _Targets(row)
        if plan.grid_owned:
            targets.project_grid(sorted(items, key=lambda i: (i.slot, i.event.index)))
            continue
        cursor = ordered[0].x
        previous = None
        for measure in _measure_groups(ordered):
            cursor = _project_measure(plan, targets, measure, cursor, previous)
            if measure[-1].event.kind == _BAR:
                previous = measure[-1].x


def _project_shadow(plan: SharedProjectionPlan, items: _Row) -> bool:
    """Validate a complete shadow block before moving any event."""
    grid = plan.dsb_shadow_grid
    if grid is None:
        return False
    positions = []
    for item in items:
        key = item.voice, item.line, item.event.index
        if key in grid.hidden_event_right_pins:
            positions.append(plan.right)
        elif key in grid.hidden_event_offsets:
            positions.append(plan.request.left + float(grid.hidden_event_offsets[key]) * plan.scale)
        else:
            return False
    for item, x in zip(items, positions, strict=True):
        item.x = x
    return True


class _Targets:
    """Keep note slots independent of bar slots, including repeated slots."""

    def __init__(self, row: _Row):
        self.notes = {i.slot: i for i in row if i.event.kind != _BAR}
        self.bars = [i for i in row if i.event.kind == _BAR]
        self.first = {i.slot: i for i in reversed(self.bars)}
        self.last = {i.slot: i for i in self.bars}
        self.tail = self.bars[-1] if self.bars else None

    def exact(self, items: _Row) -> None:
        for item in items:
            slot = item.onset_slot
            if slot is None:
                continue
            target = (self.first.get(slot, self.tail) if item.event.kind == _BAR
                      else self.notes.get(slot))
            if target is not None:
                item.x = target.x

    def project_grid(self, items: _Row) -> None:
        if any(i.onset_aligned for i in items):
            self.exact(items)
            return
        bars = iter(self.bars)
        for slot, group in groupby(items, key=lambda i: i.stream_slot):
            for item in group:
                if item.event.kind == _BAR:
                    fallback = next(bars, None)
                    target = self.first.get(slot, fallback) if slot is not None else fallback
                    if target is not None:
                        item.x = target.x
                else:
                    if slot is not None and slot in self.notes:
                        delta = self.notes[slot].x - item.x
                        item.x += delta
                        for part in group:
                            part.x += delta
                    break


def _project_matching_rhythm(plan: SharedProjectionPlan, hidden: _Row, row: _Row) -> bool:
    """A compound lyric overlay can reuse a complete visible suffix, including subdivisions."""
    policy = plan.request.policy
    if not (
        first_meter(plan.request.metrics.time_sig) == (6, 8)
        and policy.uses_primary_lyric_parallel_grid
        and policy.uses_compound_aligned_two_voice_lyric_grid
    ):
        return False
    slot = next(
        (i.stream_slot for i in hidden if i.event.kind != _BAR and i.stream_slot is not None), None
    )
    start = next((n for n, i in enumerate(row) if i.event.kind != _BAR and i.slot == slot), None)
    if slot is None or start is None:
        return False

    visible = row[start:]
    if rhythm(hidden) != rhythm(visible):
        return False
    bind_onsets(hidden, visible)
    return True


def _project_measure(
    plan: SharedProjectionPlan,
    targets: _Targets,
    measure: _Row,
    cursor: float,
    previous: float | None,
) -> float:
    """Shift complete unbeamed groups together. Mixed measures advance by intrinsic widths."""
    if any(i.onset_aligned for i in measure):
        targets.exact(measure)
        return max(i.x for i in measure)
    unit = dsb_stream_beat_unit(plan.request.metrics.time_sig)
    groups = hidden_dsb_stream_groups(measure, group_unit=unit)
    beamed = any(i.event.duration_slashes for g in groups for i in g.items)
    translate = not beamed and all(i.stream_slot is not None for g in groups for i in g.items)
    if translate:
        shift_groups(groups, targets.notes)
    elif len(measure) == 1:
        measure[0].x = cursor
        return cursor
    else:
        profile = build_legacy_intrinsic_profile(
            measure, metrics=plan.request.metrics, left=plan.request.left, lyric_text_by_event={}
        )
        widths = iter(profile.interval_widths)
        for n, stream in enumerate(groups):
            first = stream.items[0]
            slot = first.stream_slot
            if slot is not None and (
                not beamed or n == 0 or any(i.event.duration_slashes for i in stream.items)
            ):
                if slot in targets.notes:
                    cursor = targets.notes[slot].x
                elif plan.dsb_union_grid and n == 0 and previous is not None:
                    gap = _LEAD + (_ACCIDENTAL if first.event.accidental is not None else 0.0)
                    cursor = previous + gap * plan.scale
            for item in stream.items:
                item.x = cursor
                cursor += next(widths, profile.terminal_width) * plan.scale

    tail = measure[-1]
    if tail.event.kind != _BAR:
        return cursor
    key = tail.stream_slot
    bar = targets.last.get(key, targets.tail) if key is not None else targets.tail
    if bar is not None:
        tail.x = bar.x
    elif not translate:
        tail.x = cursor
    return tail.x


__all__ = ["reproject_hidden_dsb_events"]

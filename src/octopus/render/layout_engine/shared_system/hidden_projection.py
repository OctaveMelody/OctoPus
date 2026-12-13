"""Project hidden DSB rows against the final visible shared-system grid."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction, hidden_dsb_stream_groups
from ..intrinsic.builder import build_legacy_intrinsic_profile
from ..streams import dsb_stream_beat_unit, first_meter
from .dsb_gap_reserves import two_owner_trailing_dsb_topology
from .dsb_union_common import _measure_groups
from .projection import SharedProjectionPlan

_BAR = MusicTokenKind.BARLINE
_ACCIDENTAL = 3.6
_LEAD = 25.2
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
        _release_accidental(plan, items, row)


def _release_accidental(plan: SharedProjectionPlan, items: _Row, row: _Row) -> None:
    """Release the shared first accidental once for a second hidden owner."""
    topology = two_owner_trailing_dsb_topology(plan.request.rows)
    if topology is None:
        return
    owners = [plan.request.rows[i] for i in topology.owner_indices]
    if not any((r[0].voice, r[0].line) == (items[0].voice, items[0].line) for r in owners):
        return
    first = next((i for i in items if i.event.kind != _BAR), None)
    if first is None or first.event.accidental is not None:
        return
    for owner in owners:
        start = next((i for i in owner[topology.anchor_index + 1 :] if i.event.kind != _BAR), None)
        if start is not None and start.event.accidental is not None:
            break
    else:
        return
    reserve = _ACCIDENTAL * plan.scale
    target = next((i for i in row if i.event.kind != _BAR and i.slot == first.stream_slot), None)
    if target is None or abs((target.x - first.x) - reserve) > GEOMETRY_EPSILON:
        first.x -= reserve
        first.style_x = first.x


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
        item.x = item.style_x = x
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
            if slot is not None:
                target = (
                    self.first.get(slot, self.tail)
                    if item.event.kind == _BAR
                    else self.notes.get(slot)
                )
                if target is not None:
                    item.x = target.x

    def project_grid(self, items: _Row) -> None:
        if any(i.onset_aligned for i in items):
            self.exact(items)
            return
        bars = iter(self.bars)
        index = 0
        while index < len(items):
            item = items[index]
            slot = item.stream_slot
            index += 1
            if item.event.kind == _BAR:
                fallback = next(bars, None)
                target = self.first.get(slot, fallback) if slot is not None else fallback
                if target is not None:
                    item.x = target.x
                continue
            start = index - 1
            while index < len(items) and items[index].stream_slot == slot:
                index += 1
            if slot is not None and slot in self.notes:
                delta = self.notes[slot].x - item.x
                for part in items[start:index]:
                    part.x += delta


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

    # A bar is distinct from any duration, including a zero-time note.
    def rhythm(items: _Row) -> list[Fraction | None]:
        return [None if i.event.kind == _BAR else event_duration_fraction(i.event) for i in items]

    visible = row[start:]
    if rhythm(hidden) != rhythm(visible):
        return False
    for item, host in zip(hidden, visible, strict=True):
        item.onset_slot = host.slot
        item.onset_aligned = True
        item.x = host.x
    accidentals = {i.slot for r in plan.request.rows for i in r if i.event.accidental is not None}
    unit = dsb_stream_beat_unit(plan.request.metrics.time_sig)
    for measure in _measure_groups(hidden):
        for group in hidden_dsb_stream_groups(measure, group_unit=unit):
            local = any(i.event.accidental is not None for i in group.items)
            shared = any(i.onset_slot in accidentals for i in group.items)
            if local != shared:
                delta = (local - shared) * _ACCIDENTAL * plan.scale
                for item in group.items:
                    item.x += delta
    return True


def _opens_with_accidental(plan: SharedProjectionPlan, previous: float) -> bool:
    rows = plan.request.rows
    end = min(
        (i.x for r in rows for i in r if i.event.kind == _BAR and i.x > previous),
        default=float("inf"),
    )
    for row in rows:
        for measure in _measure_groups(row):
            first = next(
                (i for i in measure if i.event.kind != _BAR and previous < i.x < end), None
            )
            if first and first.event.accidental is not None:
                return True
    return False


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
    if not translate and len(measure) == 1:
        measure[0].x = cursor
        return cursor
    widths: dict[int, float] = {}
    if not translate:
        profile = build_legacy_intrinsic_profile(
            measure, metrics=plan.request.metrics, left=plan.request.left, lyric_text_by_event={}
        )
        widths = {
            id(i): profile.interval_widths[j]
            if j < len(profile.interval_widths)
            else profile.terminal_width
            for j, i in enumerate(measure)
        }

    rows = plan.request.rows
    for n, stream in enumerate(groups):
        group = stream.items
        first = group[0]
        slot = first.stream_slot
        anchor = not beamed or n == 0 or any(i.event.duration_slashes for i in group)
        if slot is not None and anchor:
            target = targets.notes.get(slot)
            if target is not None:
                delta = target.x - first.x
                if not translate:
                    cursor = target.x
                if plan.dsb_union_grid and not any(i.event.accidental is not None for i in group):
                    # The opening slot owns its reserve. Later groups use the visible column.
                    shared = any(
                        i.event.accidental is not None
                        and (
                            abs(i.x - target.x) <= 0.5 if n else previous is None and i.slot == slot
                        )
                        for r in rows
                        for i in r
                    )
                    if shared:
                        delta -= _ACCIDENTAL * plan.scale
                        if not translate:
                            cursor -= _ACCIDENTAL * plan.scale
            if plan.dsb_union_grid and n == 0 and previous is not None:
                owns = first.event.accidental is not None
                if translate:
                    if target is not None and not owns and _opens_with_accidental(plan, previous):
                        delta = previous + _LEAD * plan.scale - first.x
                else:
                    # Only the intrinsic cursor inherits a wider visible lead after a bar.
                    gap = _LEAD + (_ACCIDENTAL if owns else 0.0)
                    if target is not None:
                        lead = (target.x - previous) / plan.scale
                        if _opens_with_accidental(plan, previous):
                            lead -= _ACCIDENTAL
                        gap = max(gap, lead)
                    cursor = previous + gap * plan.scale
            if translate and target is not None:
                for i in group:
                    i.x += delta
        if not translate:
            for i in group:
                i.x = cursor
                cursor += widths[id(i)] * plan.scale
    for item in measure:
        if item.event.kind == _BAR:
            key = item.stream_slot
            bar = targets.last.get(key, targets.tail) if key is not None else targets.tail
            if bar is not None:
                cursor = item.x = bar.x
            elif not translate:
                item.x = cursor
            else:
                cursor = item.x
    return cursor


__all__ = ["reproject_hidden_dsb_events"]

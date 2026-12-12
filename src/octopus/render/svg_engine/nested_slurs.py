"""Post-layout vertical lanes for genuinely nested slur/tie geometry.

The score's ordinary note Y values are the natural anchor.  Only a semantic
parent that would draw through a child's *interior* is moved; unrelated spans
and endpoint-only contacts stay on their natural lane.  The pass mutates only
``vertical_offset`` on layout constructs, so compatibility replay can render
the exact same resolved geometry more than once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from octopus.normalization.types import MusicEvent
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutConstruct, LayoutEvent, LayoutPage
from octopus.render.layout_engine.first_tie_lift import first_tie_lift_amount

from ..svg_engine.slur_style import slur_uses_path

PATH_PATH_CLEARANCE = 8.0
ENDPOINT_ENDPOINT_CLEARANCE = 4.0
_EPSILON = 1e-6


def plan_nested_slur_lanes(
    layout: LayoutPage,
    *,
    natural_anchor: Callable[[LayoutConstruct], float] | None = None,
    lane_gap: Callable[[LayoutConstruct, LayoutConstruct], float] | None = None,
) -> None:
    """Resolve nested slur/tie lanes after all event X/Y projection is final."""

    gap_for = lane_gap or _natural_lane_gap

    def seated(item: LayoutConstruct, row: int) -> float:
        anchor = slur_stack_anchor(item, row) if natural_anchor is None else natural_anchor(item)
        return anchor + item.row_vertical_offsets.get(row, item.vertical_offset)

    all_slurs = [c for c in layout.constructs if c.kind == "slur" and c.start.event.index >= 0]
    by_id = {c.construct_id: c for c in all_slurs if c.construct_id}
    children: dict[str, list[LayoutConstruct]] = {}
    for item in all_slurs:
        # Repeated emission must recompute from natural geometry.
        item.vertical_offset = 0.0
        item.row_vertical_offsets.clear()
        parent = by_id.get(item.semantic_parent_id or "")
        if parent is not None and parent is not item:
            children.setdefault(item.semantic_parent_id or "", []).append(item)

    # Only parents need post-order processing. A child's final position feeds
    # its parent, and only the endpoint rows shared by both curves can collide.
    parents = [c for c in all_slurs if c.construct_id in children]
    parents.sort(key=lambda c: (
        _semantic_depth(c, by_id), c.start.line, c.start.slot, c.end.slot,
    ), reverse=True)
    for parent in parents:
        intervals = _rendered_intervals(parent, layout)
        offsets: dict[int, float] = {}
        occupied: set[float] = set()
        for child in children[parent.construct_id or ""]:
            spans = _rendered_intervals(child, layout)
            shared = [row for row in intervals if row in spans]
            if not shared:
                continue
            if (
                child.visual_only and parent.source_kind == child.source_kind == "tie"
                and parent.visual_start_event_index == child.end.event.index
                and any(_same_interval(intervals[row], spans[row]) for row in shared)
            ):
                continue  # Adjacent visual links deliberately share their lane.
            gap = gap_for(parent, child)
            for row in shared:
                left, right = intervals[row]
                start, end = spans[row]
                if min(right, end) - max(left, start) <= _EPSILON:
                    continue
                child_y = seated(child, row)
                occupied.add(round(child_y, 6))
                # Preserve signed corrections even for mixed-octave anchors.
                offset = -(seated(parent, row) - (child_y - gap))
                offsets[row] = min(offsets.get(row, offset), offset)
        if parent.start.line != parent.end.line:
            parent.row_vertical_offsets.update(offsets)
        elif offsets:
            inset = _interstitial_lane_offset(parent, occupied)
            parent.vertical_offset = offsets[parent.start.line] if inset is None else inset
    _plan_unresolved_span_lanes(layout, all_slurs)


def resolve_nested_slur_lanes(
    layout: LayoutPage,
    *,
    natural_anchor: Callable[[LayoutConstruct], float] | None = None,
    lane_gap: Callable[[LayoutConstruct, LayoutConstruct], float] | None = None,
) -> list[LayoutConstruct]:
    """Return nested-slur-resolved construct copies without mutating ``layout``.

    ``plan_nested_slur_lanes`` remains the historical in-place helper used by
    compatibility callers.  Late rendering uses this pure boundary instead:
    every construct is shallow-copied and its per-row offset mapping gets a
    fresh dictionary before the existing resolver runs on a temporary page.
    Layout events and other immutable/shared layout data remain shared because
    lane planning only changes construct offset fields.
    """

    constructs = [
        replace(construct, row_vertical_offsets=dict(construct.row_vertical_offsets))
        for construct in layout.constructs
    ]
    resolved_layout = replace(layout, constructs=constructs)
    plan_nested_slur_lanes(
        resolved_layout,
        natural_anchor=natural_anchor,
        lane_gap=lane_gap,
    )
    apply_first_tie_lifts(resolved_layout)
    return resolved_layout.constructs


def apply_first_tie_lifts(layout: LayoutPage) -> None:
    """Seat each flagged row's first path-style pair curve on the lifted lane.

    ``layout.first_tie_lift_rows`` is decided at layout time from the source
    line above (see ``layout_engine.first_tie_lift``).  The reference lifts
    the row's leftmost path-form parenthesized pair — tie or slur alike, as
    in I-Like p3 where the lifted curve is the ``(4// 5//)`` slur — so the
    selection ignores the tie/slur distinction.  The amount is eight pixels
    plus three per octave of the curve's highest note (Grandmas-Penghu-Bay
    p1 lifts an octave-one pair by eleven).  The lift only touches a curve
    that the nested-lane pass left at its natural offset, so nested geometry
    keeps precedence.  Later curves on the row stay natural.
    """
    if not layout.first_tie_lift_rows:
        return
    first_by_row: dict[int, LayoutConstruct] = {}
    for construct in layout.constructs:
        if construct.kind != "slur":
            continue
        if construct.start.line != construct.end.line:
            continue
        if construct.start.line not in layout.first_tie_lift_rows:
            continue
        if not slur_uses_path(construct):
            continue
        current = first_by_row.get(construct.start.line)
        if current is None or construct.start.x < current.start.x:
            first_by_row[construct.start.line] = construct
    first_span = min(
        (s.source_span.start.offset for s in layout.unresolved_span_states
         if s.family == "span" and s.page_index == layout.page_index), default=None,
    )
    for construct in first_by_row.values():
        if construct.vertical_offset != 0.0:
            continue
        if first_span is None or construct.start.event.span.start.offset <= first_span:
            octave = max(construct.start.event.octave, construct.end.event.octave)
            construct.vertical_offset = first_tie_lift_amount(octave)


def _semantic_depth(item: LayoutConstruct, by_id: dict[str, LayoutConstruct]) -> int:
    depth = 0
    seen: set[str] = set()
    current = item
    while current.semantic_parent_id and current.semantic_parent_id not in seen:
        seen.add(current.semantic_parent_id)
        current = by_id.get(current.semantic_parent_id, current)
        depth += 1
    return depth


def _same_interval(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return abs(a[0] - b[0]) <= _EPSILON and abs(a[1] - b[1]) <= _EPSILON


def _rendered_intervals(
    construct: LayoutConstruct, layout: LayoutPage,
) -> dict[int, tuple[float, float]]:
    """Visible interior by row. Keep the twelve-pixel closing cap at a narrow cut."""
    start, end = construct.start, construct.end
    path = slur_uses_path(construct)
    inset = 1.0 if path else 12.0

    def interior(left: float, right: float) -> tuple[float, float]:
        return left + inset, max(left + inset, right - inset)

    def closing(left: float) -> tuple[float, float]:
        if end.event.kind != MusicTokenKind.BARLINE and end.x - left < 24.0:
            return end.x - 12.0, end.x
        return interior(left, end.x) if start.line != end.line else interior(
            min(left, end.x), max(left, end.x)
        )

    if start.line == end.line:
        if not path and start.event.kind == MusicTokenKind.BARLINE:
            return {start.line: closing(start.x)}
        return {start.line: interior(min(start.x, end.x), max(start.x, end.x))}
    metrics = layout.metrics
    return {
        start.line: interior(start.x, float(metrics.width - metrics.margin_right)),
        end.line: closing(float(metrics.note_start_x)),
    }


def _endpoint_natural_anchor(endpoint: LayoutEvent) -> float:
    return (
        endpoint.y
        - octave_stack_lift(endpoint.event.octave)
        - fermata_lift(endpoint.event)
    )


def _interstitial_lane_offset(
    construct: LayoutConstruct, colliding_anchors: set[float]
) -> float | None:
    """Seat a mixed-octave endpoint parent between two occupied child lanes."""

    if slur_uses_path(construct):
        return None
    start_anchor = _endpoint_natural_anchor(construct.start)
    end_anchor = _endpoint_natural_anchor(construct.end)
    if start_anchor >= end_anchor or abs(start_anchor - end_anchor) <= _EPSILON:
        return None

    def occupied(lane: float) -> bool:
        return any(abs(anchor - lane) <= _EPSILON for anchor in colliding_anchors)

    if not (occupied(start_anchor) and occupied(end_anchor)):
        return None
    clearance = ENDPOINT_ENDPOINT_CLEARANCE + 3.0 * max(construct.end.event.octave, 0)
    return (end_anchor - clearance) - start_anchor


def fermata_lift(event: MusicEvent) -> float:
    """Anchor lift for slurs touching a fermata (yanchangfu) note.

    The fermata glyph occupies the default slur lane above its note, so the
    reference engraver raises any slur anchored to such a note by seven
    pixels plus three per positive octave. Corpus-verified on the octave-zero
    controls and the octave-one fermata ties of Looking-Back - Choir p4.
    """
    return 7.0 + 3.0 * max(event.octave, 0) if "yc" in event.decorations else 0.0


def sby_lift(event: MusicEvent) -> float:
    """Return the lane lift needed above a note ornament."""
    lifts = {"sby": 9.0, "sby+": 9.0, "xby": 9.0, "xby+": 9.0,
             "cy": 5.0, "cy+": 5.0, "zy": 7.0, "dy": 9.0, "hx": 5.0}
    return max((lifts.get(mark, 0.0) for mark in event.decorations), default=0.0)


def endpoint_slur_lift(event: MusicEvent) -> float:
    """Return decoration clearance for an endpoint-style slur lane."""

    return fermata_lift(event) + sby_lift(event)


def octave_stack_lift(octave: int) -> float:
    """Return the note-relative lane lift that clears octave dots.

    The first octave dot adds five pixels above the plain 26-pixel lane;
    each further dot adds eight pixels because the glyphs stack vertically.
    This preserves the established 26/31 lanes and models the corpus-proven
    39-pixel lane for a double-octave endpoint.
    """

    if octave <= 0:
        return 26.0
    return 31.0 + 8.0 * (octave - 1)


def slur_stack_anchor(construct: LayoutConstruct, row: int | None = None) -> float:
    """Return the reference stack anchor for selected construct endpoints."""

    endpoints = (construct.start, construct.end)
    selected = tuple(endpoint for endpoint in endpoints if row is None or endpoint.line == row)
    if not selected:
        selected = endpoints
    return min(
        endpoint.y
        - octave_stack_lift(endpoint.event.octave)
        - fermata_lift(endpoint.event)
        - sby_lift(endpoint.event)
        for endpoint in selected
    )


def _natural_lane_gap(parent: LayoutConstruct, child: LayoutConstruct) -> float:
    clearance = PATH_PATH_CLEARANCE if slur_uses_path(parent) else ENDPOINT_ENDPOINT_CLEARANCE
    return clearance + 3 * max(child.start.event.octave, child.end.event.octave, 0)


def _plan_unresolved_span_lanes(layout: LayoutPage, all_slurs: list[LayoutConstruct]) -> None:
    """Carry an unresolved span from a priming voice to the next eligible voice."""
    states = [s for s in layout.unresolved_span_states
              if s.page_index == layout.page_index and s.family == "span"]
    if not states:
        return

    def offset(item: LayoutConstruct) -> int:
        return item.start.event.span.start.offset

    rows: dict[tuple[int, int], list[LayoutConstruct]] = {}
    last_path: dict[int, int] = {}
    for item in all_slurs:
        if item.visual_only or not slur_uses_path(item):
            continue
        line = item.start.event.span.start.line
        last_path[line] = max(offset(item), last_path.get(line, offset(item)))
        voice = layout.source_voice_by_line.get(line)
        if voice is not None:
            rows.setdefault((voice, line), []).append(item)
    for paths in rows.values():
        paths.sort(key=lambda c: (c.start.slot, c.end.slot, offset(c)))
    ordered = sorted(rows.items(), key=lambda entry: offset(entry[1][0]))
    for state in sorted(states, key=lambda s: s.source_span.start.offset):
        start = state.source_span.start
        if state.prior_span_count > 0 and last_path.get(start.line, start.offset) <= start.offset:
            continue
        primed = False
        single_slot = None
        for (voice, _), paths in ordered:
            if not primed and voice != state.source_voice:
                continue
            row = [c for c in paths if offset(c) > start.offset]
            if not row:
                continue
            if voice == state.source_voice:
                primed = True
                single_slot = row[0].start.slot if len(row) == 1 else None
                continue
            if len(row) < 2:
                continue
            first = row[0]
            if state.source_voice != 1 and (
                first.source_kind != "tie" or first.semantic_parent_id is not None
            ):
                break
            gap = 5.0 if single_slot == first.start.slot else PATH_PATH_CLEARANCE
            lift = gap + 3.0 * max(first.start.event.octave, first.end.event.octave, 0)
            first.vertical_offset = min(first.vertical_offset, -lift)
            break


__all__ = [
    "ENDPOINT_ENDPOINT_CLEARANCE",
    "PATH_PATH_CLEARANCE",
    "octave_stack_lift",
    "endpoint_slur_lift",
    "plan_nested_slur_lanes",
    "resolve_nested_slur_lanes",
    "slur_stack_anchor",
]

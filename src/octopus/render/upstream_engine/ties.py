"""Upstream tie pairing and heights (Tier B M2-5b) — no drawing, only geometry law.

Law source: ``jianpu-spec/bin/jps2svg.py`` — ``TIE_MARK_OFF``/``_tie_obstacle``/
``_tie_lift``/``_tie_top`` :2635-2666, ``Renderer._tie_spec`` :2689-2700 and the
pairing in ``_tie_specs`` :2702-2763.

Two things here are easy to guess wrong and both are load-bearing:

* a closing paren retires the **earliest** still-open tie (``stack.pop(0)``, not a
  stack), so ``(1')`` means "close the outer one, open a new one" rather than a
  one-note tie; and
* the height of a tie depends on its nesting depth and on the marks/octave dots it
  spans, which is what ``_row_headroom`` needs before a repeat bracket can be placed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from octopus.render.upstream_engine.constants import TIE_MARK_OFF, TUP_NUM_DY, TUP_NUM_H
from octopus.render.upstream_engine.elements import NoteEl

TIE_ARC_TOP = 10.0  # :2663 arc/flat line above the endpoint
TIE_NEST_STEP = 8.0  # :2654 extra lift per nesting level
TIE_DUP_LIFT = 5.0  # :2699 second tie on the same pair


@dataclass(frozen=True, slots=True)
class TieSpec:
    """One drawn tie: its two notes plus the height its endpoint reaches."""

    start: NoteEl
    end: NoteEl
    lift: float
    multi: bool
    count: int
    level: int


def tie_obstacle(note: NoteEl) -> float:
    """Height above the row of the marks/octave dots on one note (:2638-2645)."""
    off = max((TIE_MARK_OFF.get(mark, 0.0) for mark in note.articulations), default=0.0)
    if note.octave > 0:
        return off + 5.0 + (3.0 if off else 0.0)
    return off


def tie_lift(level: int, first_obstacle: float, inside_obstacle: float) -> float:
    """Endpoint height above the row (:2648-2658)."""
    lift = 16.0 + TIE_NEST_STEP * level
    if level == 0:
        return lift + max(first_obstacle, inside_obstacle)
    # nested: the closing note's own marks no longer count, spanned notes gain 3px
    return lift + max(first_obstacle, inside_obstacle + 3.0 if inside_obstacle else 0.0)


def tie_top(lift: float, multi: bool) -> float:
    """Highest point of the tie, tuplet number included (:2661-2666)."""
    height = lift + TIE_ARC_TOP
    if multi:
        height = max(height, lift + TUP_NUM_DY + TUP_NUM_H / 2.0)
    return height


def tie_spec(a: NoteEl, b: NoteEl, level: int, count: int,
             inside: Sequence[NoteEl] = (), duplicate: bool = False) -> TieSpec:
    """Upstream ``_tie_spec``: obstacles at the ends and under the arc decide the lift."""
    obstacle_a = tie_obstacle(a)
    obstacle_b = tie_obstacle(b)
    obstacle_in = max((tie_obstacle(note) for note in inside), default=0.0)
    first = max(obstacle_a, obstacle_b) if level == 0 else obstacle_a
    lift = tie_lift(0 if duplicate else level, first, obstacle_in)
    if duplicate:
        lift += TIE_DUP_LIFT
    return TieSpec(a, b, lift, a.multi, count, 0 if duplicate else level)


def tie_pairs(elements: Sequence[object]) -> list[tuple[int, int, NoteEl, NoteEl]]:
    """Pair notes by their paren counts, first opened closed first (:2710-2731)."""
    notes: list[NoteEl] = []
    stack: list[tuple[int, NoteEl]] = []
    pairs: list[tuple[int, int, NoteEl, NoteEl]] = []
    for element in elements:
        if not isinstance(element, NoteEl):
            continue
        start = len(notes)
        notes.append(element)
        for _ in range(element.closes):
            if not stack:
                break
            index, opener = stack.pop(0)
            if index == start:
                continue  # a tie around a single note is not drawn
            pairs.append((index, start, opener, element))
        for _ in range(element.opens):
            stack.append((start, element))
    while stack:  # an open (y span is closed at the row's last note
        index, opener = stack.pop(0)
        if opener.multi and notes:
            pairs.append((index, len(notes) - 1, opener, notes[-1]))
    return pairs


def tie_specs(elements: Sequence[object]) -> list[TieSpec]:
    """Upstream ``_tie_specs``: nesting, the three-open rule and duplicate offsets."""
    notes = [element for element in elements if isinstance(element, NoteEl)]
    pairs = tie_pairs(elements)
    opens_at: dict[int, int] = {}
    for start, _end, _a, _b in pairs:
        opens_at[start] = opens_at.get(start, 0) + 1

    specs: list[TieSpec] = []
    for start, end, a, b in pairs:
        inner = sum(
            1
            for i2, j2, _a2, _b2 in pairs
            if (i2, j2) != (start, end) and start <= i2 and j2 <= end
        )
        if inner >= 2 and opens_at.get(start, 0) > 2:
            continue  # three ties opened on one note still draw only two
        specs.append(tie_spec(a, b, inner, end - start + 1, notes[start + 1 : end]))

    seen: dict[tuple[int, int], int] = {}
    out: list[TieSpec] = []
    for spec in specs:
        key = (id(spec.start), id(spec.end))
        count = seen.get(key, 0)
        seen[key] = count + 1
        if count >= 2:
            continue  # a third identical tie is not drawn
        out.append(
            tie_spec(spec.start, spec.end, 0, spec.count, duplicate=True)
            if count == 1
            else spec
        )
    return out


def tie_scan(elements: Sequence[object], depth: int = 0) -> tuple[int, int]:
    """Upstream ``_tie_scan`` (:2672-2691): how one row opens and closes ties.

    Returns ``(depth_at_row_end, closed_at_row_start)``. Ties carried in from the previous
    row can only be closed by a row-initial ``)`` -- a fresh ``(`` nests above them -- so
    ``lead`` counts the closings that actually belong to carried ties.
    """
    lead: int | None = None
    for element in elements:
        if not isinstance(element, NoteEl):
            continue
        if lead is None:
            lead = min(depth, element.closes)
        depth += element.opens - element.closes
        if depth < 0:
            depth = 0
    return depth, (lead or 0)


def tie_carries(items: Sequence[object]) -> dict[int, tuple[int, int]]:
    """Upstream ``_tie_carries`` (:2693-2717): the tie crossing each row's ends.

    Per voice, rows are threaded through :func:`tie_scan`; a row's ``carry_out`` is the
    number of ties its successor closes at its first note, and only a tie that really is
    closed there draws the row-initial hook (a source that forgets ``)`` draws nothing).
    Keyed by ``id(row)`` exactly as the reference keys ``self._tie_carry``.
    """
    info: dict[int, tuple[int, int]] = {}
    per_voice: dict[int, list[object]] = {}
    for item in items:
        voices = getattr(item, "voices", ())
        if not getattr(item, "is_system", True):
            continue
        for voice_index, row in enumerate(voices):
            per_voice.setdefault(voice_index, []).append(row)
    for rows in per_voice.values():
        previous: object | None = None
        depth = 0
        for row in rows:
            depth_at_end, lead = tie_scan(getattr(row, "elements", ()), depth)
            info[id(row)] = (min(depth, lead), 0)
            if previous is not None:
                out_carry = min(depth, lead)
                carry_in, _ = info.get(id(previous), (0, 0))
                info[id(previous)] = (carry_in, out_carry)
            previous, depth = row, depth_at_end
    return info

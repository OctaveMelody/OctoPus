"""Hairpin and duration-line SVG geometry."""

from __future__ import annotations

from octopus.render.core.elements import SvgElement
from octopus.render.core.layout_types import LayoutEvent, LayoutHairpinMark, LayoutPage

from ...parser.ast import MusicTokenKind
from .accessories import _ORNAMENT_CLEARANCE
from .constructs import _line_element


def hairpin_line_elements(layout: LayoutPage) -> list[SvgElement]:
    """Pair both attached and detached openers with the next non-barline bang.

    Keep bracket pairing for openers with no explicit terminator.
    """
    elements: list[SvgElement] = []
    by_row: dict[tuple[int, int], list[LayoutEvent]] = {}
    detached_by_row: dict[tuple[int, int], list[LayoutHairpinMark]] = {}
    for item in layout.events:
        by_row.setdefault((item.voice, item.line), []).append(item)
    for mark in layout.hairpin_marks:
        detached_by_row.setdefault((mark.host.voice, mark.host.line), []).append(mark)

    for row_key, unsorted_row in by_row.items():
        row = sorted(unsorted_row, key=lambda event: (event.slot, event.x, event.event.index))
        detached = sorted(
            detached_by_row.get(row_key, ()),
            key=lambda mark: (mark.host.slot, mark.host.x, mark.host.event.index),
        )
        pending = iter(detached)
        current = next(pending, None)
        legacy_stack: list[LayoutEvent] = []
        previous: LayoutEvent | None = None
        # Exclude the host itself even if it carries both markers.
        ends: list[LayoutEvent | None] = []
        end = None
        for host in reversed(row):
            ends.append(end)
            if host.event.kind != MusicTokenKind.BARLINE and "!" in (host.event.code or ""):
                end = host
        for item, terminator in zip(row, reversed(ends), strict=True):
            while current and current.host.event.index == item.event.index:
                elements.extend(detached_hairpin_lines(current, terminator=terminator))
                current = next(pending, None)
            raw = item.event.raw
            if "<" not in raw and ">" not in raw:
                continue
            if terminator is not None:
                elements.extend(_hairpin(item, terminator, "<" in raw))
            else:
                legacy_stack.extend([item] * raw.count("<"))
                for _ in range(raw.count(">")):
                    if legacy_stack:
                        elements.extend(matched_hairpin_lines(legacy_stack.pop(), item))
                    else:
                        elements.extend(unmatched_hairpin_lines(previous or item, item))
            previous = item
        for start in legacy_stack:
            elements.extend(unmatched_hairpin_lines(start, start))
        while current:
            elements.extend(detached_hairpin_lines(current))
            current = next(pending, None)
    return elements


def _hairpin(host: LayoutEvent, end: LayoutEvent, open_right: bool) -> list[SvgElement]:
    return hairpin_wedge_lines(
        host, host.x - 7, host.y - _hairpin_vertex_offset(host), end.x + 7, open_right=open_right
    )


def matched_hairpin_lines(start: LayoutEvent, end: LayoutEvent) -> list[SvgElement]:
    x1 = start.x + 16
    x2 = max(end.x - 6, x1 + 24)
    midpoint = (x1 + x2) / 2
    y = min(start.y, end.y) - 36
    return [
        *hairpin_wedge_lines(start, x1, y, midpoint, open_right=True),
        *hairpin_wedge_lines(start, midpoint + 18, y, x2, open_right=False),
    ]


def unmatched_hairpin_lines(start: LayoutEvent, end: LayoutEvent) -> list[SvgElement]:
    x1 = min(start.x, end.x) + 12
    x2 = max(start.x, end.x) + 42
    y = min(start.y, end.y) - 36
    return hairpin_wedge_lines(start, x1, y, x2, open_right=">" not in end.event.raw)


def _hairpin_vertex_offset(item: LayoutEvent) -> float:
    """Pixels above the opener note that the hairpin vertex sits.

    Oracle probes 2026-08-28 (F1–F5, D1–D6): a plain opener sits at −30; a
    high-octave mark and an opening tie/slur parenthesis each clear one more
    lane (+8); a ``&yc`` mark or double accent clears +10; a single accent
    clears +5.  Low-octave commas do not move the vertex (probe F3).
    """

    event = item.event
    offset = 30.0 + max((_ORNAMENT_CLEARANCE.get(mark, 0) for mark in event.decorations), default=0)
    if any(mark in event.decorations for mark in ("sby+", "xby+", "cy+")):
        offset += 5
    if getattr(event, "octave", 0) and event.octave > 0:
        offset += 8
    # The anchor note sits under an overhead tie/slur arc whenever its code
    # carries a paren — an opening ``(`` for raw-attached openers, or either
    # paren for the standalone-modifier forms that close on the host
    # (oracle probes P1–P8).  One lane total, even when both appear.
    code = event.code or ""
    for ornament in ("sby", "xby", "cy"):
        if f"{ornament}+" in event.decorations:
            code = code.replace(f"&{ornament}+", f"&{ornament}")
    if "(" in code or ")" in code:
        offset += 8
    if "yc" in tuple(getattr(event, "decorations", ()) or ()) or "++" in code:
        offset += 10
    elif "+" in code:
        offset += 5
    return offset


def detached_hairpin_lines(
    mark: LayoutHairpinMark,
    *,
    terminator: LayoutEvent | None = None,
) -> list[SvgElement]:
    """Render a source modifier whose neighboring semantic boundary is explicit."""

    return _hairpin(mark.host, terminator or mark.boundary, mark.direction == "<")


def hairpin_wedge_lines(
    source: LayoutEvent,
    x1: float,
    y: float,
    x2: float,
    *,
    open_right: bool,
) -> list[SvgElement]:
    return [
        _line_element(
            x1=x1,
            y1=y if open_right else y + delta,
            x2=x2,
            y2=y + delta if open_right else y,
            source_event_index=source.event.index,
            construct_ids=source.event.construct_ids,
            data_construct="hairpin",
        )
        for delta in (5, -5)
    ]


__all__ = [
    "hairpin_line_elements",
    "hairpin_wedge_lines",
    "detached_hairpin_lines",
    "matched_hairpin_lines",
    "unmatched_hairpin_lines",
]

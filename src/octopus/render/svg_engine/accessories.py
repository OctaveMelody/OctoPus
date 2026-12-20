"""Event accessory and decoration rendering policy.

This module owns only per-event element construction.  Page-level ordering,
standalone marks, and compatibility reordering remain in ``render.svg``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from octopus.normalization.types import MusicEvent

from ...parser.ast import MusicTokenKind
from ..core.elements import SvgElement, _format_reference_number
from ..core.glyphs import get_accidental_glyph, get_decoration_glyph
from ..core.layout_types import LayoutEvent
from .primitives import use_element


@dataclass(frozen=True, slots=True)
class DecorationPlacement:
    """Host-relative coordinates for a score decoration.

    Decoration X is host-relative.  The postfix hairpin terminator is the one
    source-owned dynamic exception: its mark shares the terminator's left lane.
    """

    x_offset: float = 0.0
    y_offset: int = 0


_ORNAMENT_CLEARANCE = {
    "sby": 12,
    "sby+": 12,
    "xby": 12,
    "xby+": 12,
    "zy": 10,
    "dy": 12,
    "hx": 8,
    "cy": 8,
    "cy+": 8,
}


def upper_clearance_levels(event: MusicEvent, *, starts_upper_span: bool = False) -> int:
    """Return semantic clearance levels above a note for attached marks.

    Positive octave marks occupy one 8px lane each.  An opening tie or slur
    occupies one additional lane.  Modifier constructs whose source contains
    an explicit span opener pass ``starts_upper_span`` because that opener is a
    separate parser event rather than a role on the host note.
    """

    role_start = any(
        role.split(":")[-1] == "start"
        and any(part in {"tie", "slur"} for part in role.split(":")[:-1])
        for role in event.construct_roles
    )
    return max(event.octave, 0) + int(starts_upper_span or role_start)


def decoration_placement(
    event: MusicEvent,
    decoration: str,
    *,
    decorations: tuple[str, ...] = (),
    starts_upper_span: bool = False,
) -> DecorationPlacement:
    """Clear the upper octave stack, opening curves and any ornaments above the host."""
    clearance = max((_ORNAMENT_CLEARANCE.get(m, 0) for m in decorations), default=0)
    if is_dynamic_decoration(decoration):
        if event.raw.endswith(">"):
            return DecorationPlacement(-25.0, -18 - clearance)
        levels = upper_clearance_levels(event, starts_upper_span=starts_upper_span)
        return DecorationPlacement(y_offset=-3 - clearance - 8 * levels)
    y = -8 * max(event.octave, 0)
    if decoration == "yc":
        return DecorationPlacement(y_offset=y - clearance)
    if decoration in _ORNAMENT_CLEARANCE:
        return DecorationPlacement(20.0 if decoration == "hx" else 0.0, y)
    return DecorationPlacement()


def _accessory(
    event: MusicEvent, glyph: str, x: float, y: int, *, dot: bool = False
) -> SvgElement:
    return use_element(
        glyph, x=_format_reference_number(x), y=y, layer="accessory",
        source_event_index=event.index,
        extra_attrs=(("data-construct", "augmentation-dot"),) if dot else (),
    )


def event_accessories(
    item: LayoutEvent, marks: Sequence[SvgElement] = (),
) -> tuple[list[SvgElement], list[SvgElement]]:
    """Build note accessories and collect dynamics for the later paint pass."""
    event = item.event
    # The shape of digit 4 shifts the dot 2.5 pixels right of the note anchor.
    x = item.x + (2.5 if (event.code or "").startswith("4") else 0.0)
    y = int(item.y) + (2 if item.block in {"bz", "bz-hidden"} else 0)
    if event.octave > 0:
        glyph, step = "yingao_gao", -8
    else:
        glyph, step = "yingao_di", 6
        y += 1 + 4 * event.duration_slashes
    group = [_accessory(event, glyph, x, y + i * step) for i in range(abs(event.octave))]
    accidental = get_accidental_glyph(event.accidental) if event.accidental else None
    defer = "ykh" in event.decorations
    if accidental and not defer:
        group.append(_accessory(event, accidental, item.x, int(item.y)))

    deferred: list[SvgElement] = []
    dynamics: list[SvgElement] = []
    for mark in ordered_decorations(event.decorations):
        if event.kind != MusicTokenKind.BARLINE:
            if mark == "dc":
                continue
            if mark == "fine":
                mark = "f"
        element = decoration_element(item, event, mark)
        if element is None:
            continue
        if mark == "zkh":
            group.append(element)
        elif is_dynamic_decoration(mark):
            dynamics.append(element)
        else:
            deferred.append(element)

    group.extend(
        _accessory(event, "fudian", item.x + i * 6, int(item.y), dot=True)
        for i in range(event.duration_dots)
    )
    group.extend(marks)
    group.extend(deferred)
    if accidental and defer:
        group.append(_accessory(event, accidental, item.x, int(item.y)))
    return group, dynamics


def decoration_element(
    item: LayoutEvent, event: MusicEvent, decoration: str, *,
    detached: bool = False, starts_upper_span: bool = False,
) -> SvgElement | None:
    glyph: str | None
    if decoration == "zkh" and not detached:
        glyph = "kuohu_zuo_bian" if item.block in {"bz", "bz-hidden"} else "kuohu_zuo"
    elif decoration == "ykh":
        glyph = "kuohu_you"
    else:
        glyph = get_decoration_glyph(decoration)
        if not glyph:
            return None
    # Clearance uses the tallest ornament, so repeated marks do not add lanes.
    marks = item.event.decorations + event.decorations if detached else event.decorations
    placement = decoration_placement(
        item.event, decoration, decorations=marks, starts_upper_span=starts_upper_span,
    )
    return use_element(
        glyph,
        x=_format_reference_number(item.x + placement.x_offset),
        y=int(item.y) + placement.y_offset,
        layer="decoration",
        construct_ids=event.construct_ids if detached and decoration != "ykh" else (),
        source_event_index=event.index,
    )


def ordered_decorations(decorations: tuple[str, ...]) -> tuple[str, ...]:
    """Keep opening hooks before closing hooks and other decorations."""

    # Python's stable sort keeps source order among marks of equal priority.
    priority = {"zkh": 0, "ykh": 1, "yc": 3}
    return tuple(sorted(decorations, key=lambda mark: priority.get(mark, 2)))


def is_dynamic_decoration(decoration: str) -> bool:
    glyph_id = get_decoration_glyph(decoration)
    return glyph_id is not None and glyph_id.startswith("lidu_")


__all__ = [
    "DecorationPlacement",
    "decoration_placement",
    "event_accessories",
    "is_dynamic_decoration",
    "ordered_decorations",
    "upper_clearance_levels",
]

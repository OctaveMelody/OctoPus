"""Event accessory and decoration rendering policy.

This module owns only per-event element construction.  Page-level ordering,
standalone marks, and compatibility reordering remain in ``render.svg``.
"""

from __future__ import annotations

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


def event_pitch_accessory_item_elements(item: LayoutEvent, event: MusicEvent) -> list[SvgElement]:
    """Place octave dots before the accidental, except for a deferred right hook."""
    # The shape of digit 4 shifts the dot 2.5 pixels right of the note anchor.
    x = item.x + (2.5 if (event.code or "").startswith("4") else 0.0)
    y = int(item.y) + (2 if item.block in {"bz", "bz-hidden"} else 0)
    if event.octave > 0:
        glyph, step = "yingao_gao", -8
    else:
        glyph, step = "yingao_di", 6
        y += 1 + 4 * event.duration_slashes
    dots = [_accessory(event, glyph, x, y + i * step) for i in range(abs(event.octave))]
    return dots + _accidental(item, event, deferred=False)


def event_deferred_accidental_item_elements(
    item: LayoutEvent, event: MusicEvent
) -> list[SvgElement]:
    return _accidental(item, event, deferred=True)


def _accidental(item: LayoutEvent, event: MusicEvent, *, deferred: bool) -> list[SvgElement]:
    if not event.accidental or ("ykh" in event.decorations) != deferred:
        return []
    glyph = get_accidental_glyph(event.accidental)
    return [] if glyph is None else [_accessory(event, glyph, item.x, int(item.y))]


def event_augmentation_dot_item_elements(item: LayoutEvent, event: MusicEvent) -> list[SvgElement]:
    return [
        _accessory(event, "fudian", item.x + i * 6, int(item.y), dot=True)
        for i in range(event.duration_dots)
    ]


def _decoration_element(item: LayoutEvent, event: MusicEvent, decoration: str) -> SvgElement | None:
    glyph: str | None
    if decoration == "zkh":
        glyph = left_parenthesis_glyph_id(item, event)
    elif decoration == "ykh":
        glyph = "kuohu_you"
    else:
        glyph = get_decoration_glyph(decoration)
        if not glyph:
            return None
    placement = decoration_placement(event, decoration, decorations=event.decorations)
    return use_element(
        glyph,
        x=_format_reference_number(item.x + placement.x_offset),
        y=int(item.y) + placement.y_offset,
        layer="decoration",
        source_event_index=event.index,
    )


def event_decoration_item_elements(
    item: LayoutEvent,
    event: MusicEvent,
    *,
    phase: str,
) -> list[SvgElement]:
    """Build decorations for the opening, deferred, or complete phase."""

    elements: list[SvgElement] = []
    for decoration in ordered_decorations(event.decorations):
        if decoration in {"fine", "dc"} and event.kind != MusicTokenKind.BARLINE:
            continue
        if phase == "opening" and decoration != "zkh":
            continue
        if phase == "deferred" and decoration == "zkh":
            continue
        if phase in {"opening", "deferred"} and is_dynamic_decoration(decoration):
            continue
        if element := _decoration_element(item, event, decoration):
            elements.append(element)
    return elements


def event_dynamic_decoration_item_elements(
    item: LayoutEvent,
    event: MusicEvent,
) -> list[SvgElement]:
    """Keep source order. A note-attached fine mark supplies its leading f dynamic."""
    elements = []
    for mark in event.decorations:
        dynamic = "f" if mark == "fine" and event.kind != MusicTokenKind.BARLINE else mark
        if is_dynamic_decoration(dynamic) and (use := _decoration_element(item, event, dynamic)):
            elements.append(use)
    return elements


def ordered_decorations(decorations: tuple[str, ...]) -> tuple[str, ...]:
    """Keep opening hooks before closing hooks and other decorations."""

    # Python's stable sort keeps source order among marks of equal priority.
    priority = {"zkh": 0, "ykh": 1, "yc": 3}
    return tuple(sorted(decorations, key=lambda mark: priority.get(mark, 2)))


def is_dynamic_decoration(decoration: str) -> bool:
    glyph_id = get_decoration_glyph(decoration)
    return glyph_id is not None and glyph_id.startswith("lidu_")


def left_parenthesis_glyph_id(item: LayoutEvent, event: MusicEvent) -> str:
    if item.block in {"bz", "bz-hidden"}:
        return "kuohu_zuo_bian"
    return "kuohu_zuo"


__all__ = [
    "DecorationPlacement",
    "decoration_placement",
    "event_augmentation_dot_item_elements",
    "event_decoration_item_elements",
    "event_deferred_accidental_item_elements",
    "event_dynamic_decoration_item_elements",
    "event_pitch_accessory_item_elements",
    "is_dynamic_decoration",
    "left_parenthesis_glyph_id",
    "ordered_decorations",
    "upper_clearance_levels",
]

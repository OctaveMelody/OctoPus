"""Standalone mark and inline time-signature element construction."""

from __future__ import annotations

from octopus.normalization.types import MusicEvent

from ...parser.ast import MusicTokenKind
from ..core.annotations import _inline_time_signature
from ..core.elements import RenderElement, SvgElement, _format_reference_number
from ..core.glyphs import get_decoration_glyph
from ..core.layout_types import (
    DEFAULT_SCORE_TEXT_FONT,
    GEOMETRY_EPSILON,
    LayoutMark,
    LayoutPage,
)
from .accessories import decoration_placement, is_dynamic_decoration
from .primitives import attrs as _attrs
from .primitives import text_element as _text_element
from .primitives import use_element as _use_element

_Host = tuple[int, int, int]


def _marks_by_host(
    layout: LayoutPage, *, meters_only: bool = False,
) -> tuple[dict[_Host, LayoutMark], dict[_Host, list[SvgElement]], dict[_Host, list[SvgElement]]]:
    """Index marks after row projection. The last time signature owns each host."""
    meters: dict[_Host, LayoutMark] = {}
    decorations: dict[_Host, list[SvgElement]] = {}
    local: dict[_Host, list[SvgElement]] = {}
    for mark in layout.marks:
        host = mark.host
        key = host.voice, host.line, host.slot
        if _inline_time_signature(mark) is not None:
            meters[key] = mark
        elif not meters_only and mark.placement != "ending-label":
            group = decorations if _is_standalone_glyph_decoration_mark(mark) else local
            group.setdefault(key, []).extend(_mark_element(mark))
    return meters, decorations, local


def _inline_time_signature_x(mark: LayoutMark, layout: LayoutPage) -> float:
    """A leading meter sits on the bar. Later meters sit one scaled step to its right."""
    host = mark.host
    if (host.event.code or "").startswith("|n"):
        return host.x
    scale = host.projection_scale
    if host.projection_kind == "grid" and scale is not None:
        return host.x + 25.0 * scale
    # For ordinary rows the next note reveals the local stretch. Its opening
    # parenthesis adds 12.5 units to the plain bar and meter gap of 35 + 25.
    follower = min((
        i for i in layout.events if i.page_index == host.page_index and i.line == host.line
        and i.x > host.x + GEOMETRY_EPSILON
        and i.event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE, MusicTokenKind.REST}
    ), key=lambda i: i.x, default=None)
    if follower is None:
        return host.x + (20 if scale is None else 25.0 * scale)
    gap = 72.5 if any("zkh" in d for d in follower.event.decorations) else 60.0
    return host.x + (follower.x - host.x) * (25.0 / gap)


def _is_standalone_glyph_decoration_mark(mark: LayoutMark) -> bool:
    e = mark.event
    if e.kind != MusicTokenKind.DECORATION or not e.decorations:
        return False
    first = e.decorations[0]
    return first == "ykh" or (
        get_decoration_glyph(first) is not None and not is_dynamic_decoration(first)
    )


def _inline_time_signature_elements(
    mark: LayoutMark,
    layout: LayoutPage,
) -> list[RenderElement]:
    signature = _inline_time_signature(mark)
    if signature is None:
        return []
    numerator, denominator = signature
    x = _inline_time_signature_x(mark, layout)
    y = mark.host.y

    def glyph(name: str, dy: int) -> RenderElement:
        return RenderElement(
            glyph_id="linshi_paihao_" + name,
            code=None,
            time=None,
            audio=None,
            x=x,
            y=float(int(y + dy)),
            notepos=None,
            source_event_index=mark.host.event.index,
            layer="inline-time-signature",
            construct_ids=mark.event.construct_ids,
        )

    return [
        *(glyph("shuzi_" + d, -10) for d in numerator),
        glyph("fenxian", 0),
        *(glyph("shuzi_" + d, 10) for d in denominator),
    ]


def score_text_attrs(dy: float) -> tuple[tuple[str, str], ...]:
    """Score annotations and repeat-ending labels share the same typography."""
    return _attrs(
        ("dy", _format_reference_number(dy)),
        ("fill", "#303030"),
        ("font-size", "12"),
        ("font-family", DEFAULT_SCORE_TEXT_FONT),
        ("xml:space", "preserve"),
    )


def score_text_clearance_levels(event: MusicEvent) -> int:
    """Reserve an extra lane anywhere in a tie or slur, including its closing note."""
    participates_in_upper_span = any(
        any(part in {"tie", "slur"} for part in role.split(":")) for role in event.construct_roles
    )
    return max(event.octave, 0) + int(participates_in_upper_span)


def _mark_element(mark: LayoutMark) -> list[SvgElement]:
    event, host = mark.event, mark.host
    decoration = (
        event.decorations[0]
        if event.kind == MusicTokenKind.DECORATION and event.decorations
        else None
    )
    if decoration == "sbf" and len(event.decorations) == 1:
        return []
    if decoration in {"fine", "dc"} and host.event.kind != MusicTokenKind.BARLINE:
        return []
    ending = mark.placement == "ending-label"
    if decoration and not ending:
        hook = decoration == "ykh"
        glyph = "kuohu_you" if hook else get_decoration_glyph(decoration)
        if glyph:
            placement = decoration_placement(
                host.event,
                decoration,
                decorations=tuple(dict.fromkeys((*host.event.decorations, *event.decorations))),
                starts_upper_span=mark.starts_upper_span,
            )
            return [
                _use_element(
                    glyph,
                    x=_format_reference_number(host.x if hook else host.x + placement.x_offset),
                    y=int(host.y) + placement.y_offset,
                    layer="decoration",
                    source_event_index=event.index,
                    construct_ids=() if hook else event.construct_ids,
                )
            ]
    if ending:
        # The label follows the shifted bracket corner at a leading repeat.
        x = host.x + (-3 if (host.event.code or "").startswith("|n") else 5)
        y = host.y - 20 - 10 * max(mark.ending_plus_count, 0)
        dy = 4.026
    else:
        x, y = host.x - 6, host.y - 24
        dy = 4.026 - 8 * score_text_clearance_levels(host.event)
    return [
        _text_element(
            x=_format_reference_number(x), y=_format_reference_number(y),
            text=event.value or event.raw.strip('"'),
            layer="mark",
            source_event_index=event.index,
            construct_ids=event.construct_ids,
            extra_attrs=score_text_attrs(dy),
        )
    ]


__all__ = [
    "_inline_time_signature",
    "_inline_time_signature_elements",
    "_is_standalone_glyph_decoration_mark",
    "_mark_element",
    "_marks_by_host",
    "score_text_attrs",
    "score_text_clearance_levels",
]

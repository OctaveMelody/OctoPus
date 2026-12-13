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
    LayoutEvent,
    LayoutMark,
    LayoutPage,
)
from .accessories import decoration_placement, is_dynamic_decoration
from .primitives import attrs as _attrs
from .primitives import text_element as _text_element
from .primitives import use_element as _use_element

_Host = tuple[int, int, int]


def _meter_marks(layout: LayoutPage) -> dict[_Host, LayoutMark]:
    return {
        (m.host.voice, m.host.line, m.host.slot): m
        for m in layout.marks
        if _inline_time_signature(m) is not None
    }


def _marks_by_host(
    layout: LayoutPage,
) -> tuple[dict[_Host, list[SvgElement]], dict[_Host, list[SvgElement]]]:
    decorations: dict[_Host, list[SvgElement]] = {}
    local: dict[_Host, list[SvgElement]] = {}
    for mark in layout.marks:
        if _is_standalone_glyph_decoration_mark(mark):
            group = decorations
        elif mark.placement == "ending-label" or _inline_time_signature(mark) is not None:
            continue
        else:
            group = local
        h = mark.host
        group.setdefault((h.voice, h.line, h.slot), []).extend(_mark_element(mark))
    return decorations, local


def _inline_time_signature_x(mark: LayoutMark, layout: LayoutPage) -> float:
    # Oracle-verified 2026-07 (150 labels, 14 pages): a leading meter barline
    # (code |n'p:X/Y') carries its fraction stack centered on the barline
    # itself, while a mid-system meter barline places the stack one
    # within-beat step (25 natural units) to the right of the barline, in
    # stretched space.  The legacy constant +20 px was only an accidental
    # approximation of 25 * 0.8.
    host = mark.host
    if (host.event.code or "").startswith("|n"):
        return host.x
    if host.projection_kind == "grid":
        # On the shared duration grid projection_scale is the exact geometric
        # ratio, so 25 * scale reproduces the reference even when the row's
        # post-barline gap deviates from the plain 60 (As-Wished-Choir S1).
        scale = host.projection_scale
        if scale is not None:
            return host.x + 25.0 * scale
    next_event = _next_row_event(layout, host)
    if next_event is not None:
        # The reference reserves one within-beat step (25) of meter-label
        # width after a mid-system meter barline on top of the plain 35
        # barline gap, so the following note sits 60 natural units away and
        # carries the row's geometric scale.  A &zkh-decorated follower adds
        # its own 12.5 lead-in (Flower-Not-Flower p1 row 3, Autumn-Cicada
        # p1 row 7: 72.5 in both).
        reserve = 60.0
        if any("zkh" in decoration for decoration in next_event.event.decorations):
            reserve += 12.5
        return host.x + (next_event.x - host.x) * (25.0 / reserve)
    scale = host.projection_scale
    if scale is None:
        return host.x + 20
    return host.x + 25.0 * scale


def _next_row_event(layout: LayoutPage, host: LayoutEvent) -> LayoutEvent | None:
    return min(
        (
            i
            for i in layout.events
            if i.page_index == host.page_index
            and i.line == host.line
            and i.x > host.x + GEOMETRY_EPSILON
            and i.event.kind
            in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE, MusicTokenKind.REST}
        ),
        key=lambda i: i.x,
        default=None,
    )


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
    """Return the reference style attributes for score text marks.

    Quoted score annotations and repeat-ending labels share the same SVG
    typography.  Keeping the attributes in one helper is important here:
    attribute order is part of the reference serialization, not merely a
    browser rendering detail.
    """

    return _attrs(
        ("dy", _format_reference_number(dy)),
        ("fill", "#303030"),
        ("font-size", "12"),
        ("font-family", DEFAULT_SCORE_TEXT_FONT),
        ("xml:space", "preserve"),
    )


def score_text_clearance_levels(event: MusicEvent) -> int:
    """Return the upper-lane clearance required by a score-text host.

    One 8px lane is reserved for each positive octave marker.  Any host that
    participates in a tie or slur needs one additional lane so text attached
    to an inside or closing note does not touch the construct.  Dynamics only
    need opener clearance, so this deliberately extends their shared base
    policy for score text.
    """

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
    # Ending labels sit by the bar. Ordinary annotations clear the upper note lane.
    if ending:
        attrs = _attrs(
            ("text-anchor", "start"), ("font-size", "12"), ("data-construct", "ending-label")
        )
    else:
        attrs = score_text_attrs(4.026 - 8 * score_text_clearance_levels(host.event))
    return [
        _text_element(
            x=_format_reference_number(host.x + (10 if ending else -6)),
            y=_format_reference_number(host.y - (9 if ending else 24)),
            text=event.value or event.raw.strip('"'),
            layer="mark",
            source_event_index=event.index,
            construct_ids=event.construct_ids,
            extra_attrs=attrs,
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
    "_meter_marks",
]

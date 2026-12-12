"""Primitive SVG element constructors shared by render passes."""

from __future__ import annotations

from ..core.elements import SvgElement, _format_reference_number
from ..core.layout_types import LayoutConstruct


def attrs(*items: tuple[str, object | None]) -> tuple[tuple[str, str], ...]:
    """Convert optional SVG attribute values to serialized string pairs."""

    return tuple((key, str(value)) for key, value in items if value is not None)


def curve_element(
    construct: LayoutConstruct, x1: float, base_y: float, x2: float, label: str | None = None
) -> SvgElement:
    """Draw the shared closed curve at a caller-supplied baseline."""
    control_offset = 0.3 * (x2 - x1) - 0.4
    number = _format_reference_number
    path = (
        f"M {number(x1)},{number(base_y)} "
        f"C {number(x1 + control_offset)},{number(base_y - 10)},"
        f"{number(x2 - control_offset)},{number(base_y - 10)},"
        f"{number(x2)},{number(base_y)} "
        f"M {number(x2)},{number(base_y)} "
        f"C  {number(x2 - control_offset)},{number(base_y - 9)},"
        f"{number(x1 + control_offset)},{number(base_y - 9)},"
        f"{number(x1)},{number(base_y)}"
    )
    return SvgElement(
        tag="path",
        layer="construct",
        source_event_index=construct.start.event.index,
        attrs=attrs(
            ("d", path),
            ("stroke-width", "0.5"),
            ("stroke", "#1b1b1b"),
            ("data-construct", label),
        ),
        construct_ids=construct.start.event.construct_ids,
    )


def text_element(
    *,
    x: str | float,
    y: str | float,
    text: str,
    layer: str,
    source_event_index: int | None = None,
    construct_ids: tuple[str, ...] = (),
    synthetic: bool = False,
    extra_attrs: tuple[tuple[str, str], ...] = (),
) -> SvgElement:
    """Construct an SVG ``text`` element without serializing it."""

    return SvgElement(
        tag="text",
        layer=layer,
        source_event_index=source_event_index,
        attrs=(("x", str(x)), ("y", str(y)), *extra_attrs),
        text=text,
        construct_ids=construct_ids,
        synthetic=synthetic,
    )


def use_element(
    glyph_id: str,
    *,
    x: str | float,
    y: str | float,
    layer: str,
    source_event_index: int | None = None,
    construct_ids: tuple[str, ...] = (),
    synthetic: bool = False,
    extra_attrs: tuple[tuple[str, str], ...] = (),
) -> SvgElement:
    """Construct an SVG ``use`` element without serializing it."""

    return SvgElement(
        tag="use",
        layer=layer,
        source_event_index=source_event_index,
        attrs=(
            ("x", str(x)),
            ("y", str(y)),
            ("xlink:href", f"#{glyph_id}"),
            *extra_attrs,
            ("xmlns:xlink", "http://www.w3.org/1999/xlink"),
        ),
        construct_ids=construct_ids,
        synthetic=synthetic,
    )


__all__ = ["attrs", "text_element", "use_element"]

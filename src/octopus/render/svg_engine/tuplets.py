"""SVG construction for explicit tuplets."""

from __future__ import annotations

from ..core.elements import SvgElement, _format_reference_number
from ..core.layout_types import LayoutConstruct, PageMetrics
from .primitives import curve_element
from .primitives import use_element as _use_element


def tuplet_elements(
    construct: LayoutConstruct,
    metrics: PageMetrics | None,
) -> list[SvgElement]:
    """Build the number and curve together from the final note positions."""
    if metrics is not None and metrics.lianyinxian_type == "2":
        return []
    start, end = construct.start, construct.end
    left = start.x + 1
    right = max(end.x - 1, left + 12)
    y = min(start.y, end.y) - 5 * max(start.event.octave, end.event.octave, 0)
    return [
        curve_element(construct, left, y - 16, right),
        _use_element(
            f"lianyin_shuzi_{construct.tuplet_count}",
            x=_format_reference_number((left + right) / 2),
            y=_format_reference_number(y - 23),
            layer="construct",
            source_event_index=construct.start.event.index,
            construct_ids=construct.start.event.construct_ids,
        ),
    ]


__all__ = ["tuplet_elements"]

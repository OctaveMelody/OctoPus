"""Reference-compatible planning and SVG construction for explicit tuplets."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.elements import SvgElement, _format_reference_number
from ..core.layout_types import LayoutConstruct, PageMetrics
from .primitives import curve_element
from .primitives import use_element as _use_element


@dataclass(frozen=True, slots=True)
class TupletGeometry:
    """Resolved reference coordinates for one visible tuplet."""

    path_x1: float
    path_x2: float
    path_y: float
    number_x: float
    number_y: float


def plan_tuplet_geometry(
    construct: LayoutConstruct,
    metrics: PageMetrics | None,
) -> TupletGeometry | None:
    """Return visible tuplet geometry, or ``None`` for style-2 suppression."""

    if metrics is not None and metrics.lianyinxian_type == "2":
        return None

    raw_x2 = max(construct.end.x, construct.start.x + 12)
    path_x1 = construct.start.x + 1
    path_x2 = max(raw_x2 - 1, path_x1 + 12)
    octave_clearance = 5 * max(
        construct.start.event.octave,
        construct.end.event.octave,
        0,
    )
    note_y = min(construct.start.y, construct.end.y)
    return TupletGeometry(
        path_x1=path_x1,
        path_x2=path_x2,
        path_y=note_y - 16 - octave_clearance,
        number_x=(path_x1 + path_x2) / 2,
        number_y=note_y - 23 - octave_clearance,
    )


def tuplet_elements(
    construct: LayoutConstruct,
    metrics: PageMetrics | None,
) -> list[SvgElement]:
    """Build the reference-visible path and number for one explicit tuplet."""

    geometry = plan_tuplet_geometry(construct, metrics)
    if geometry is None:
        return []
    return [
        curve_element(construct, geometry.path_x1, geometry.path_y, geometry.path_x2),
        _use_element(
            f"lianyin_shuzi_{construct.tuplet_count}",
            x=_format_reference_number(geometry.number_x),
            y=_format_reference_number(geometry.number_y),
            layer="construct",
            source_event_index=construct.start.event.index,
            construct_ids=construct.start.event.construct_ids,
        ),
    ]


__all__ = ["TupletGeometry", "plan_tuplet_geometry", "tuplet_elements"]

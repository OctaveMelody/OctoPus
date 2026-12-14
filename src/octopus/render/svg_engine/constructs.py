"""Pure SVG construct geometry and element construction.

Page-level construct grouping and compatibility replay stay in ``render.svg``.
This module owns the geometry for slurs, ties, blocks, and endings. Tuplet
geometry lives in ``tuplets.py``; slur/tie style selection lives in
``slur_style.py``.
"""

from __future__ import annotations

from octopus.render.core.elements import SvgElement, _format_reference_number
from octopus.render.core.layout_types import LayoutConstruct, LayoutEvent, LayoutMark, PageMetrics

from ...parser.ast import MusicTokenKind
from .marks import score_text_attrs as _score_text_attrs
from .nested_slurs import endpoint_slur_lift as _endpoint_slur_lift
from .nested_slurs import octave_stack_lift as _octave_stack_lift
from .nested_slurs import slur_stack_anchor as _slur_stack_anchor
from .primitives import attrs as _attrs
from .primitives import curve_element
from .primitives import text_element as _text_element
from .primitives import use_element as _use_element
from .slur_style import slur_uses_path as _path_slur_style
from .tuplets import tuplet_elements as _tuplet_elements


def _construct_element(
    construct: LayoutConstruct,
    metrics: PageMetrics | None = None,
    *,
    ending_label: LayoutMark | None = None,
    ending_chain_terminal_end_x: float | None = None,
) -> list[SvgElement]:
    start, end = construct.start, construct.end
    if construct.kind == "slur":
        if start.event.index < 0 or not _path_slur_style(construct):
            return _endpoint_slur_elements(construct, metrics)
        y = _slur_stack_anchor(construct) + 1 + _vertical_offset(construct, start.line)
        x1, x2 = start.x + 1, end.x - 1
        if start.line != end.line or x2 <= x1:
            x2 = max(x2, x1 + 12)
        return [curve_element(construct, x1, y + 9, x2, "slur")]
    if construct.kind == "tuplet":
        if construct.lianyinxian_type == "2":
            return _endpoint_slur_elements(construct, metrics)
        return _tuplet_elements(construct, metrics)
    if construct.kind == "block":
        return _block_construct_elements(construct)
    if construct.kind == "ending":
        return _ending_construct_elements(
            construct, ending_label, metrics=metrics,
            ending_chain_terminal_end_x=ending_chain_terminal_end_x,
        )
    x1 = start.x + 2
    x2 = max(end.x - 2, x1 + 12)
    y = min(start.y, end.y) - 25
    number = _format_reference_number
    path = (
        f"M {number(x1)} {number(y + 8)} L {number(x1)} {number(y)} "
        f"L {number(x2)} {number(y)} L {number(x2)} {number(y + 8)}"
    )
    return [SvgElement(
        tag="path", layer="construct", source_event_index=start.event.index,
        attrs=_attrs(("d", path), ("fill", "none"), ("stroke", "#1b1b1b"),
                     ("data-construct", construct.kind)),
    )]


def _ending_construct_elements(
    construct: LayoutConstruct,
    label: LayoutMark | None,
    *,
    metrics: PageMetrics | None = None,
    ending_chain_terminal_end_x: float | None = None,
) -> list[SvgElement]:
    # Only the opening and closing systems carry ink for a multi-row ending.
    first, last = construct.ending_is_first_segment, construct.ending_is_last_segment
    if not first and not last:
        return []
    start, end = construct.start, construct.end
    origin = (metrics.note_start_x if metrics else start.x) - 7
    x1 = start.x + (-6 if (start.event.code or "").startswith("|n") else 2) if first else origin
    lane_offset = 10 * max(construct.ending_plus_count, 0)
    y = min(start.y, end.y) - 30 - lane_offset
    elements: list[SvgElement] = []

    def line(ax: float, ay: float, bx: float, by: float) -> None:
        elements.append(_line_element(
            x1=ax, y1=ay, x2=bx, y2=by,
            source_event_index=construct.start.event.index,
            construct_ids=construct.start.event.construct_ids,
        ))

    if first and not construct.ending_open_start:
        line(x1, y + 10, x1, y)
    if (
        ending_chain_terminal_end_x is not None
        and start.line != end.line and first and last
        and metrics is not None
    ):
        # Finish the opening row before switching to the closing row's origin.
        line(x1, y, ending_chain_terminal_end_x, y)
        x1 = origin
        y = end.y - 30 - lane_offset
    x2 = max(end.x - 2, x1 + 12) if last else end.x + 1
    line(x1, y, x2, y)
    if last and construct.ending_explicit_close:
        line(x2, y + 10, x2, y)
    if label is not None:
        elements.extend(_ending_label_element(label))
    return elements


def _line_element(
    *,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    source_event_index: int | None,
    construct_ids: tuple[str, ...] = (),
    data_construct: str | None = None,
    stroke_width: float = 1,
) -> SvgElement:
    number = _format_reference_number
    return SvgElement(
        tag="line", layer="construct", source_event_index=source_event_index,
        construct_ids=construct_ids,
        attrs=_attrs(
            ("x1", number(x1)), ("y1", number(y1)), ("x2", number(x2)), ("y2", number(y2)),
            ("stroke-width", stroke_width), ("stroke", "#1b1b1b"), ("fill", "none"),
            ("data-construct", data_construct),
        ),
    )


def _ending_label_element(mark: LayoutMark) -> list[SvgElement]:
    event = mark.event
    text = event.value or event.raw.strip('"')
    # A leading-barline opener (``|/[``) anchors the label eight pixels left
    # of a plain opener's anchor, matching its shifted bracket corner.
    is_leading_opener = (mark.host.event.code or "").startswith("|n")
    label_x = mark.host.x - 3 if is_leading_opener else mark.host.x + 5
    return [
        _text_element(
            x=_format_reference_number(label_x),
            y=_format_reference_number(
                mark.host.y - 20 - 10 * max(mark.ending_plus_count, 0)
            ),
            text=text,
            layer="mark",
            source_event_index=event.index,
            construct_ids=event.construct_ids,
            extra_attrs=_score_text_attrs(4.026),
        )
    ]


def _block_construct_elements(construct: LayoutConstruct) -> list[SvgElement]:
    # A ``{bz ...}`` block carries no frame of its own.  Its raised bian notes
    # and any attached ``zkh``/octave accessories are emitted by the event and
    # accessory streams; the authoritative corpus has no rectangle for the
    # hidden alternate span.
    if construct.start.block in {"bz", "bz-hidden"}:
        return []
    y = min(construct.start.y, construct.end.y) - 25
    return [_block_brace(construct, "dakuohu_zuo_2", construct.start.x, y)]


def _block_brace(construct: LayoutConstruct, glyph: str, x: float, y: float) -> SvgElement:
    return _use_element(
        glyph,
        x=_format_reference_number(x),
        y=_format_reference_number(y),
        layer="construct",
        source_event_index=construct.start.event.index,
        extra_attrs=(("data-construct", "block"),),
    )


def _endpoint_slur_elements(
    construct: LayoutConstruct, metrics: PageMetrics | None
) -> list[SvgElement]:
    """Split cross-row hooks at the page edges and keep each row's own lift."""
    def anchor(item: LayoutEvent) -> float:
        y = item.y + _vertical_offset(construct, item.line) - _endpoint_slur_lift(item.event)
        return y - _octave_stack_lift(item.event.octave)

    def connector(x1: float, x2: float, y: float) -> SvgElement:
        return _line_element(
            x1=x1, y1=y + 0.8, x2=x2, y2=y + 0.8,
            source_event_index=construct.start.event.index, stroke_width=1.2,
        )

    def hook(glyph: str, x: float, baseline: float) -> SvgElement:
        return _use_element(
            glyph, x=_format_reference_number(x), y=_format_reference_number(baseline + 0.05),
            layer="construct", source_event_index=construct.start.event.index,
        )

    start, end = construct.start, construct.end
    x1, x2 = start.x, end.x
    left, right = x1 + 12, x2 - 12
    start_bar = start.event.kind == MusicTokenKind.BARLINE
    end_bar = end.event.kind == MusicTokenKind.BARLINE
    a = x1 + 6.8 if start_bar else left + 0.8
    b = x2 - 5.0 if end_bar else right + 1.0
    start_y, end_y = anchor(start), anchor(end)
    split = start.line != end.line
    if not split:
        start_y = end_y = min(start_y, end_y)

    elements: list[SvgElement] = []
    if not start_bar:
        elements.append(hook("lianyinxian_zuo", left, start_y))
    if split:
        # Paint the outgoing line before the incoming hook on the next row.
        edge = float(metrics.width - metrics.margin_right - 2 if metrics else max(x1, x2))
        if edge > a:
            elements.append(connector(a, edge, start_y))
        a = float(metrics.note_start_x if metrics else min(x1, x2))
    if not end_bar:
        elements.append(hook("lianyinxian_you", right, end_y))
    # Zero-width barlines can coincide with the note. Avoid a backwards connector.
    if b > a or not (split or start_bar or end_bar):
        elements.append(connector(a, b, end_y))
    return elements


def _vertical_offset(construct: LayoutConstruct, line: int) -> float:
    return construct.row_vertical_offsets.get(line, construct.vertical_offset)


__all__ = [
    "_block_construct_elements",
    "_construct_element",
    "_endpoint_slur_elements",
    "_ending_construct_elements",
    "_ending_label_element",
    "_line_element",
    "_path_slur_style",
]

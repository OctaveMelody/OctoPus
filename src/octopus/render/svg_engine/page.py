"""Page-level SVG assembly in visual and glyph definition order."""

from __future__ import annotations

from collections.abc import Callable

from octopus.font_profile import regular_text_width
from octopus.normalization.types import ScoreModel
from octopus.render.core.elements import SvgElement
from octopus.render.core.layout_types import LayoutPage

from .header import header_elements
from .primitives import text_element
from .score_stream import _score_stream_elements
from .types import GraceRenderPlan


def _roman_number(number: int) -> str:
    parts = []
    for value, symbol in (
        (1000, "M"),
        (900, "CM"),
        (500, "D"),
        (400, "CD"),
        (100, "C"),
        (90, "XC"),
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    ):
        count, number = divmod(number, value)
        parts.append(symbol * count)
    return "".join(parts)


def _footer_x(x: float, anchor: str, page_width: int, text_width: float) -> float:
    if anchor == "start":
        return min(x, page_width - 12 - text_width)
    if anchor == "end":
        return max(x, 12 + text_width)
    return x


def page_streams(
    model: ScoreModel,
    layout: LayoutPage,
    page_index: int,
    grace_plan: GraceRenderPlan,
    *,
    custom_elements: Callable[[ScoreModel, int], list[SvgElement]],
) -> tuple[list[SvgElement], list[SvgElement]]:
    """Return the visual body and definition traversal with a shared header and footer."""
    elements = [
        SvgElement(
            tag="rect",
            layer="background",
            source_event_index=None,
            attrs=(
                ("x", "0"),
                ("y", "0"),
                ("height", "100%"),
                ("width", "100%"),
                ("fill", "#ffffff"),
            ),
            synthetic=True,
        )
    ]
    if page_index == 0:
        elements.extend(header_elements(layout))
    score, definitions = _score_stream_elements(layout, grace_plan)
    body = elements + score
    elements.extend(definitions)
    footer = custom_elements(model, page_index)
    metrics = layout.metrics
    if metrics.has_footer:
        font_size = 12
        footer_style = (
            ("font-family", metrics.lyric_font),
            ("font-size", str(font_size)),
            ("fill", "#1b1b1b"),
        )
        bottom_y = metrics.height - 12
        top_y = font_size + 12
        positions = {
            "left": (max(12, metrics.margin_left), "start"),
            "center": (metrics.width / 2, "middle"),
            "right": (metrics.width - max(12, metrics.margin_right), "end"),
        }

        def add(text: str, position: str, *, stack: bool = False) -> None:
            top = position.startswith("top_")
            x, anchor = positions[position.removeprefix("top_")]
            y = top_y if top else bottom_y
            if stack:
                y += 16 if top else -16
            sources = model.page_config.get("_font_sources")
            width = regular_text_width(
                text, metrics.lyric_font, font_size, sources if isinstance(sources, dict) else None
            )
            footer.append(
                text_element(
                    x=_footer_x(x, anchor, metrics.width, width),
                    y=y,
                    text=text,
                    layer="footer",
                    synthetic=True,
                    extra_attrs=(*footer_style, ("text-anchor", anchor)),
                )
            )

        credit = metrics.footer_credit_position
        number = metrics.footer_page_number_position
        has_credit = metrics.footer_credit and bool(metrics.footer_credit_text)
        if has_credit:
            add(metrics.footer_credit_text, credit)
        if metrics.has_page_number:
            style = metrics.footer_page_number
            fmt = _roman_number if style in ("roman", "roman_total") else str
            label = fmt(page_index + 1)
            if style in ("total", "roman_total"):
                label += f"/{fmt(len(model.pages))}"
            add(
                label,
                number,
                stack=has_credit and credit.startswith("top_") == number.startswith("top_"),
            )
    return body + footer, elements + footer


__all__ = ["page_streams"]

"""SVG page-header rendering."""

from __future__ import annotations

import re
from decimal import Decimal

from ..core.elements import SvgElement
from ..core.glyphs import get_key_glyphs, get_time_signature_glyphs
from ..core.layout_types import LayoutPage
from .primitives import attrs as _attrs
from .primitives import text_element
from .primitives import use_element as _use_element

_TEMPO_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_TEMPO_NUMBER_WITH_WORDS = re.compile(r"(\d+(?:\.\d+)?)\s+(\S.*)")


def _dy(coefficient: float, size: int) -> str:
    """Reference vertical offset: ``coefficient × size``, exact decimal, trailing zeros stripped."""
    text = format(Decimal(str(coefficient)) * size, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


# Reference header text sizes. Tempo and credits do not scale with ``geci_size``;
# they use a fixed 16 px (19 px when the lyric font is KaiTi).
HEADER_TEXT_SIZE = 16
KAITI_TEXT_SIZE = 19


def _header_text(
    text: str,
    x: str | float,
    y: float,
    size: int,
    font: str,
    offset: float,
    anchor: str | None = None,
    *,
    bold: bool = False,
    tempo: str | None = None,
) -> SvgElement:
    return text_element(
        x=x,
        y=y,
        text=text,
        layer="header",
        synthetic=True,
        extra_attrs=_attrs(
            ("dy", _dy(offset, size)),
            ("text-anchor", anchor),
            ("fill", "#1b1b1b"),
            ("style", "font-weight:bold;" if bold else None),
            ("font-size", size),
            ("font-family", font),
            ("data-jiepai", tempo),
        ),
    )


def header_elements(layout: LayoutPage) -> list[SvgElement]:
    header, m = layout.header, layout.metrics
    center = f"{m.width / 2:.0f}"
    elements = []
    if header.title:
        elements.append(
            _header_text(
                header.title,
                center,
                m.title_y,
                m.title_size,
                m.title_font,
                0.8355,
                "middle",
                bold=True,
            )
        )
    if header.subtitle:
        y = m.title_y + 56 + m.header_content_offset_y
        elements.append(
            _header_text(
                header.subtitle,
                center,
                y,
                m.subtitle_size,
                m.subtitle_font or m.title_font,
                0.8355,
                "middle",
            )
        )
    if header.key or header.time_sig:
        elements.extend(key_sig_elements(layout, header.key, header.time_sig))
    if header.tempo:
        elements.extend(tempo_elements(layout, header.tempo))
    # Credits keep a fixed size and move up one row without a tempo.
    size = KAITI_TEXT_SIZE if m.lyric_font == "KaiTi" else HEADER_TEXT_SIZE
    bottom = m.credit_y - (0 if header.tempo else 30)
    for i, (label, value) in enumerate(reversed(header.credits)):
        text = f"{value} {label}" if label else value
        elements.append(
            _header_text(
                text, m.width - m.margin_right, bottom - i * 21, size, m.lyric_font, -0.1645, "end"
            )
        )
    return elements


def key_sig_elements(layout: LayoutPage, key: str, time_sig: str) -> list[SvgElement]:
    metrics = layout.metrics
    elements: list[SvgElement] = []
    x = metrics.margin_left
    y = metrics.key_y
    key_glyphs = get_key_glyphs(key)
    for g in key_glyphs:
        attrs = (("code", key), ("data-diaohao", "true")) if "data-diaohao" in g else ()
        elements.append(
            _use_element(
                g["glyph"],
                x=x + g.get("offset_x", 0),
                y=y,
                layer="header",
                synthetic=True,
                extra_attrs=attrs,
            )
        )
    if time_sig:
        # Start the meter ten pixels beyond the last key glyph.
        x += max((g.get("offset_x", 0) for g in key_glyphs), default=40) + 10
        for g in get_time_signature_glyphs(time_sig, metrics.note_font):
            dy = -12 if g.get("is_numerator") else 12 if g.get("is_denominator") else 0
            elements.append(
                _use_element(
                    g["glyph"],
                    x=x + g.get("offset_x", 0),
                    y=y + dy,
                    layer="header",
                    synthetic=True,
                    extra_attrs=(("fill", "#414141"),) if dy > 0 else (),
                )
            )
    return elements


def tempo_elements(layout: LayoutPage, tempo: str) -> list[SvgElement]:
    """Render a number with optional words, or a plain tempo direction."""
    m = layout.metrics
    x, y = m.margin_left, m.tempo_y
    value = tempo.strip()
    words = _TEMPO_NUMBER_WITH_WORDS.fullmatch(value)
    number = words.group(1) if words else value if _TEMPO_NUMBER.fullmatch(value) else None
    elements = []
    if number:
        elements.append(_use_element("jiepaifu", x=x, y=y, layer="header", synthetic=True))
        x += 32
        tempo = f"{number} {words.group(2)}" if words else number
    elements.append(
        _header_text(tempo, x, y + 1, HEADER_TEXT_SIZE, m.lyric_font, 0.3355, tempo=number)
    )
    return elements


__all__ = ["header_elements", "key_sig_elements", "tempo_elements"]

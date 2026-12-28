"""Definition ordering and serialization for SVG pages."""

from __future__ import annotations

import html
import re
from collections.abc import Mapping

from ..core.elements import SvgElement
from ..core.glyphs import load_glyph
from ..core.layout_types import DEFAULT_NOTE_SIZE

_GLYPH_REF_RE = re.compile(r'(?:xlink:)?href="#([^"]+)"')
_GRACE_COMPOSITE_RE = re.compile(r"[qh]y\d+_\d+")

_SELF_CLOSING_GLYPH_ELEMENT = re.compile(r'<([a-z]+)([^>]*?)\s*/>')


def _compact_defs_xml(xml: str) -> str:
    """Rewrite self-closing glyph elements to the compact build's explicit close.

    The compact reference tool build serializes defs leaf elements as
    ``<path ...></path>`` instead of ``<path ... />`` when the caller chooses
    the compact serialization profile.
    """

    return _SELF_CLOSING_GLYPH_ELEMENT.sub(r'<\1\2></\1>', xml)


def render_defs(
    body_elements: list[SvgElement],
    extra_defs: Mapping[str, str] | None = None,
    *,
    note_size: int,
    compact_profile: bool = False,
) -> str:
    """Resolve each used glyph once, including dependencies of generated graces."""
    emitted: set[str] = set()
    parts: list[str] = []

    def emit(key: str) -> None:
        if key in emitted:
            return
        emitted.add(key)
        xml = extra_defs.get(key) if extra_defs else None
        if xml is None:
            if key in {"shuzi_b_", "xiaojiexian_none"}:
                xml = f'<g id="{key}"></g>'
            elif _GRACE_COMPOSITE_RE.fullmatch(key) or (xml := load_glyph(key)) is None:
                return
            xml = xml.rstrip()
            if note_size != DEFAULT_NOTE_SIZE and re.fullmatch(
                r"shuzi_[abc]_(?:bian_)?[0-9x]", key
            ):
                scale = f"{note_size / DEFAULT_NOTE_SIZE:.6g}"
                content = xml.replace(f'id="{key}"', "", 1)
                xml = f'<g id="{key}" transform="scale({scale})">{content}</g>'
        for ref in _GLYPH_REF_RE.findall(xml):
            emit(html.unescape(ref))
        parts.append(_compact_defs_xml(xml) if compact_profile else xml)

    for element in body_elements:
        if (glyph := element.glyph_id) is not None:
            emit(glyph)
    return "<defs>\n" + "".join(parts) + "</defs>"


__all__ = ["_compact_defs_xml", "render_defs"]

"""Definition ordering and serialization for SVG pages."""

from __future__ import annotations

import html
import re
from collections.abc import Mapping

from ..core.elements import SvgElement
from ..core.glyphs import load_all_glyphs
from ..core.layout_types import DEFAULT_NOTE_SIZE
from .graces import _catalog_grace_defs_by_id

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
    include_catalog_graces: bool = True,
    compact_profile: bool = False,
) -> str:
    """Emit supporting glyphs in first-use order and defer grace composites."""
    definitions = {
        key: xml.rstrip() for key, xml in load_all_glyphs().items()
        if include_catalog_graces or not _GRACE_COMPOSITE_RE.fullmatch(key)
    }
    if note_size != DEFAULT_NOTE_SIZE:
        scale = f"{note_size / DEFAULT_NOTE_SIZE:.6g}"
        for key, xml in definitions.items():
            if re.fullmatch(r"shuzi_[abc]_(?:bian_)?(?:[0-9]|x)", key):
                content = xml.replace(f'id="{key}"', "", 1)
                definitions[key] = f'<g id="{key}" transform="scale({scale})">{content}</g>'
    for key in ("shuzi_b_", "xiaojiexian_none"):
        definitions[key] = f'<g id="{key}"></g>'
    if include_catalog_graces:
        definitions.update(_catalog_grace_defs_by_id())
    if extra_defs:
        definitions.update(extra_defs)

    emitted: set[str] = set()
    ordinary: list[str] = []
    composites: list[str] = []

    def emit(key: str, *, support: bool = False) -> None:
        if key in emitted or key not in definitions:
            return
        emitted.add(key)
        xml = definitions[key]
        composite = _GRACE_COMPOSITE_RE.fullmatch(key)
        if support or composite:
            for ref in _GLYPH_REF_RE.findall(xml):
                emit(html.unescape(ref), support=True)
        target = composites if composite and not support else ordinary
        target.append(_compact_defs_xml(xml) if compact_profile else xml)

    for element in body_elements:
        if (glyph := element.glyph_id) is not None:
            emit(glyph)
    return "<defs>\n" + "".join(ordinary + composites) + "</defs>"


__all__ = ["_compact_defs_xml", "render_defs"]

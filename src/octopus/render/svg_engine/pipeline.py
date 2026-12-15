"""Assemble one SVG page in fixed document order."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from ..core.elements import SvgElement


def render_svg_document(
    *,
    width: float,
    height: float,
    background: SvgElement,
    definitions: str,
    score_elements: Sequence[SvgElement],
    serialize: Callable[[SvgElement], str],
) -> str:
    """Serialize one page using the fixed reference document pass order."""

    root = (
        f'<svg width="{width}" height="{height}" version="1.1" '
        f'viewBox="0 0 {width} {height}" encoding="UTF-8" '
        'xmlns="http://www.w3.org/2000/svg">'
    )
    fragments = [root, serialize(background), definitions]
    fragments.extend(map(serialize, score_elements))
    parts = [part for part in fragments if part]
    return "".join(parts[:3]) + "".join("\n" + part for part in parts[3:]) + "</svg>"


__all__ = ["render_svg_document"]

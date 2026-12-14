"""Pure grace-glyph construction helpers."""

from __future__ import annotations

import html
import re
from itertools import groupby
from types import MappingProxyType

from octopus.render.core.elements import SvgElement, _format_reference_number
from octopus.render.core.layout_types import LayoutPage

from ...parser.ast import MusicTokenKind
from .primitives import use_element as _use_element
from .types import GraceGlyphNote, GraceRenderPlan


def parse_catalog_grace_notes(raw: str) -> tuple[GraceGlyphNote, ...]:
    """Parse the compact catalog grace spelling into glyph-note metadata."""

    return tuple(
        GraceGlyphNote(int(pitch), marks.count("'") - marks.count(","), marks.count("/"))
        for pitch, marks in re.findall(r"([1-7])([',/]*)", raw)
    )


def _use(glyph: str, x: float, y: float) -> str:
    return (
        f'<use x="{format_grace_number(x)}" y="{format_grace_number(y)}" '
        f'xlink:href="#{glyph}" xmlns:xlink="http://www.w3.org/1999/xlink" ></use>'
    )


def generated_grace_glyph(
    glyph_id: str,
    children: tuple[GraceGlyphNote, ...],
    *,
    connector_glyph: str = "yiyinxian_qian",
) -> str:
    """Serialize one generated grace glyph definition."""

    parts = [f'<g id="{html.escape(glyph_id)}">']
    beams = max((c.duration_slashes + 1 for c in children), default=0)
    for level in range(1, beams + 1):
        parts.extend(generated_grace_beam_lines(children, level))
    for index, child in enumerate(children):
        x = index * 7
        parts.extend(generated_grace_octave_uses(x, child.octave, child.duration_slashes))
        parts.append(_use(f"yiyin_shuzi_{child.pitch}", x, -17))

    count = len(children)
    cx = {1: -0.5, 2: 3, 3: 6.5}.get(count, max(count - 1, 0) * 3.5)
    if count == 1:
        note = children[0]
        low = -note.octave
        cy = -17 + 2 * note.duration_slashes
        if low > 0:
            cy = grace_lower_octave_y(note.duration_slashes) + 3 * (low - 1) - int(low == 1)
    elif any(c.octave < 0 for c in children):
        cy = -11
    else:
        cy = -15 if beams > 1 else -17
    parts.extend((_use(connector_glyph, cx, cy), "</g>"))
    return "".join(parts)


def generated_grace_beam_lines(
    children: tuple[GraceGlyphNote, ...],
    beam_index: int,
) -> list[str]:
    runs = groupby(range(len(children)), lambda i: children[i].duration_slashes + 1 >= beam_index)
    lines = []
    for draw, indices in runs:
        if draw:
            start = next(indices)
            lines.append(generated_grace_beam_line(start, max(indices, default=start), beam_index))
    return lines


def generated_grace_beam_line(start_index: int, end_index: int, beam_index: int) -> str:
    y = -10.5 + (beam_index - 1) * 2
    return (
        f'<line x1="{format_grace_number(start_index * 7 - 3.5)}" '
        f'y1="{format_grace_number(y)}" '
        f'x2="{format_grace_number(end_index * 7 + 3.5)}" '
        f'y2="{format_grace_number(y)}" stroke-width="1" stroke="#1b1b1b" ></line>'
    )


def generated_grace_octave_uses(x: int, octave: int, duration_slashes: int) -> list[str]:
    glyph_id = "yiyin_yingao_gao" if octave > 0 else "yiyin_yingao_di"
    y = -18 if octave > 0 else grace_lower_octave_y(duration_slashes)
    return [_use(glyph_id, x, y + i * (-4 if octave > 0 else 3)) for i in range(abs(octave))]


def grace_lower_octave_y(duration_slashes: int) -> int:
    return -12 + duration_slashes * 2


def format_grace_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.1f}"


def _grace_catalog() -> dict[str, str]:
    """Keep catalog order and the distinct octave spellings for pitch one."""
    groups = ["1/", "1", "h1", "h1/", "1,/", "1,", "h1,,", "h1,,/", "1'/", "1''", "h1'", "h1''/"]
    for n in range(2, 8):
        for upper in ("", ",", "'"):
            for prefix in ("", "h"):
                groups.extend((f"{prefix}{n}{upper}", f"{prefix}{n}{upper * 2}/"))
    clusters = ("23", "23/4", "3/4/", "45/", "5/6", "1/2/3/", "5/67/")
    groups.extend(prefix + cluster for prefix in ("", "h") for cluster in clusters)
    order = (*range(12), *range(84, 98), *range(12, 84))
    return {
        f"[{value}]": f"{'h' if value.startswith('h') else 'q'}y{i}_0"
        for i in order
        for value in (groups[i],)
    }


_SIMPLE_GRACE_GLYPHS = _grace_catalog()


def _grace_render_plan(layout: LayoutPage, page_index: int) -> GraceRenderPlan:
    """Build generated definitions and their host references in one source-order pass."""
    catalog = _uses_catalog_grace_glyphs(layout)
    groups: dict[tuple[int, int, int], list[SvgElement]] = {}
    defs: dict[str, str] = {}
    for index, grace in enumerate(layout.graces):
        host = grace.host
        children = tuple(
            GraceGlyphNote(c.pitch, c.octave, c.duration_slashes)
            for c in grace.children if c.pitch is not None and c.pitch not in (8, 9)
        )
        if catalog:
            glyph = _SIMPLE_GRACE_GLYPHS[grace.raw]
            count = max(len(children), 1)
            x = host.x + 15 if grace.raw.startswith("[h") else host.x - 5 - 7 * count
        elif children:
            glyph = f"qy{index}_{page_index}"
            x = host.x - (5 + 7 * len(children))
            defs[glyph] = generated_grace_glyph(glyph, children)
        else:
            continue
        element = _use_element(
            glyph, x=_format_reference_number(x), y=_format_reference_number(host.y),
            layer="grace", source_event_index=host.event.index,
            construct_ids=host.event.construct_ids, extra_attrs=(("data-construct", "grace"),),
        )
        groups.setdefault((host.voice, host.line, host.slot), []).append(element)
    hosts = MappingProxyType({key: tuple(group) for key, group in groups.items()})
    return GraceRenderPlan(hosts, MappingProxyType(defs), catalog)


def _uses_catalog_grace_glyphs(layout: LayoutPage) -> bool:
    """Recognize a complete homogeneous grace sample row from its structure."""

    if not layout.graces:
        return False
    musical_host_keys = {
        (item.voice, item.line, item.slot)
        for item in layout.events
        if item.event.kind
        in {
            MusicTokenKind.NOTE,
            MusicTokenKind.REST,
            MusicTokenKind.RHYTHM_NOTE,
            MusicTokenKind.HIDDEN_REST,
            MusicTokenKind.EXTENSION,
        }
    }
    raw_values = tuple(grace.raw for grace in layout.graces)
    hosts = tuple((grace.host.voice, grace.host.line, grace.host.slot) for grace in layout.graces)
    if (
        set(hosts) != musical_host_keys
        or len(set(raw_values)) != len(raw_values)
        or not all(raw in _SIMPLE_GRACE_GLYPHS for raw in raw_values)
    ):
        return False

    coverage = {(raw.startswith("[h"), len(parse_catalog_grace_notes(raw))) for raw in raw_values}
    max_arity = max((arity for _, arity in coverage), default=0)
    if max_arity < 2:
        return False
    required_coverage = {
        (is_half, arity) for arity in range(1, max_arity + 1) for is_half in (False, True)
    }
    return coverage == required_coverage


def _catalog_grace_defs_by_id() -> dict[str, str]:
    return {
        glyph_id: generated_grace_glyph(
            glyph_id,
            parse_catalog_grace_notes(raw),
            connector_glyph="yiyinxian_hou" if raw.startswith("[h") else "yiyinxian_qian",
        )
        for raw, glyph_id in _SIMPLE_GRACE_GLYPHS.items()
    }


__all__ = [
    "format_grace_number",
    "generated_grace_beam_line",
    "generated_grace_beam_lines",
    "generated_grace_glyph",
    "generated_grace_octave_uses",
    "grace_lower_octave_y",
    "parse_catalog_grace_notes",
]

"""Emit semantic constructs through the renderer's ordered compatibility stream."""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

from octopus.render.core.elements import SvgElement, _format_reference_number
from octopus.render.core.layout_types import (
    LayoutConstruct,
    LayoutEvent,
    LayoutMark,
    LayoutPage,
    LayoutVoiceBrace,
)

from ...parser.ast import MusicTokenKind
from ..core.layout_widths import NOTE_WIDTH
from ..core.source_timing import duration_fraction, project_source_onset, source_onsets
from .construct_emission import late_construct_emission_plan
from .constructs import _block_brace, _construct_element, _ending_label_element, _line_element
from .event_policy import dsb_close_barline as _dsb_close_barline
from .nested_slurs import resolve_nested_slur_lanes
from .primitives import text_element as _text_element
from .primitives import use_element as _use_element

_DSB_CLOSE_BRACE_BARLINE_CLEARANCE = 8.0
_RenderedConstruct = tuple[LayoutConstruct, list[SvgElement]]


def _construct_elements(layout: LayoutPage) -> list[SvgElement]:
    elements: list[SvgElement] = []
    for construct in layout.constructs:
        elements.extend(_construct_element(construct, layout.metrics))
    return elements


def _early_construct_elements(layout: LayoutPage) -> list[SvgElement]:
    # BZ blocks have no frame. Their notes use the normal event stream.
    elements = _voice_caption_elements(layout)
    for brace in layout.voice_braces:
        elements.extend(_voice_brace_elements(brace))
    return elements


def _late_construct_elements(layout: LayoutPage) -> list[SvgElement]:
    return [element for _, elements in _late_construct_stream(layout) for element in elements]


def _late_construct_stream(layout: LayoutPage) -> list[_RenderedConstruct]:
    """Emit hidden rows once, then repeat accumulated voices in order with their owners."""
    resolved_constructs = resolve_nested_slur_lanes(layout)
    plan = late_construct_emission_plan(layout, constructs=resolved_constructs)
    rendered = [
        (item.construct, _construct_element(item.construct, layout.metrics))
        for item in plan.late
    ]
    labels = layout.source_voice_by_line
    eligible = all(
        _source_voice_replay_topology_is_eligible(layout, construct, elements)
        for construct, elements in rendered
    )
    source_voices = {
        labels.get(construct.start.event.span.start.line)
        for construct, _ in rendered
        if not _construct_is_dsb_owned(construct)
    }
    # Only fully mapped polyphony can distinguish Q0 from Q1 and ignore visual row order.
    by_source = eligible and len(source_voices) >= 2

    hidden = {id(event) for event in layout.hidden_events}
    groups: dict[int, list[_RenderedConstruct]] = {}
    priority: dict[int, float] = {}
    single_pass: list[_RenderedConstruct] = []
    for construct, elements in rendered:
        start = construct.start
        once = _construct_is_dsb_owned(construct) if by_source else id(start) in hidden
        if once:
            single_pass.append((construct, elements))
            continue
        line = start.event.span.start.line
        voice = labels[line] if by_source else max(1, labels.get(line, 0))
        key = line if by_source else start.y
        priority[voice] = min(priority.get(voice, key), key)
        groups.setdefault(voice, []).append((construct, elements))

    # Nested DSB material and fallback batches keep the closing order of dangling spans.
    close_first = not by_source or any(c.semantic_parent_id for c, _ in single_pass)

    def position(pair: _RenderedConstruct) -> tuple[int, float, float]:
        c = pair[0]
        # Stacked fragments share a line even when their vertical coordinates differ.
        x = c.end.x if close_first and c.inside_dangling_span else c.start.x
        return c.start.line, x, c.end.x

    result = sorted(single_pass, key=position)
    prefix: list[_RenderedConstruct] = []
    for voice in sorted(groups, key=priority.__getitem__):
        prefix.extend(sorted(groups[voice], key=position))
        result.extend(prefix)
    return result


def _source_voice_replay_topology_is_eligible(
    layout: LayoutPage,
    construct: LayoutConstruct,
    elements: list[SvgElement],
) -> bool:
    """Return whether a late slur has the verified page-local topology."""
    start, end = construct.start, construct.end
    if construct.kind == "tuplet":
        if not _construct_elements_are_tuplet(elements):
            return False
    elif construct.kind == "slur" and construct.source_kind in {"tie", "slur"}:
        if not _construct_elements_are_replayable_slurs(elements):
            return False
    else:
        return False
    if (start.page_index, start.voice, start.line) != (end.page_index, end.voice, end.line):
        return False
    if start.event.span.start.line != end.event.span.start.line:
        return False
    if start.event.span.start.line not in layout.source_voice_by_line:
        return False
    return all(
        logical is None
        or (logical.page_index, logical.event.span.start.line)
        == (start.page_index, start.event.span.start.line)
        for logical in (construct.logical_start, construct.logical_end)
    )


def _construct_is_dsb_owned(construct: LayoutConstruct) -> bool:
    """Return whether a slur is owned by a DSB hidden/block stream."""
    return any(
        block in {"dsb", "dsb-hidden"}
        for block in (construct.start.block, construct.end.block)
    )


def _construct_elements_are_slur_paths(elements: list[SvgElement]) -> bool:
    return bool(elements) and all(
        element.tag == "path" and dict(element.attrs).get("data-construct") == "slur"
        for element in elements
    )


def _construct_elements_are_tuplet(elements: list[SvgElement]) -> bool:
    """Return whether the elements form a visible tuplet arc and label."""
    if len(elements) != 2 or elements[0].tag != "path" or elements[1].tag != "use":
        return False
    href = dict(elements[1].attrs).get("href") or dict(elements[1].attrs).get("xlink:href")
    return href is not None and href.startswith("#lianyin_shuzi_")


def _construct_elements_are_replayable_slurs(elements: list[SvgElement]) -> bool:
    """Return whether a construct is an ordinary path or endpoint slur stream."""
    return _construct_elements_are_slur_paths(elements) or _construct_elements_are_endpoint_slurs(
        elements
    )


def _construct_elements_are_endpoint_slurs(elements: list[SvgElement]) -> bool:
    """Return whether elements form one complete renderer endpoint-slur stream."""
    glyphs = [
        (
            dict(element.attrs).get("href", "")
            or dict(element.attrs).get("xlink:href", "")
        ).removeprefix("#")
        for element in elements
        if element.tag == "use"
    ]
    if not all(element.tag in {"use", "line"} for element in elements):
        return False
    if len(elements) == 1:
        attributes = dict(elements[0].attrs)
        if elements[0].tag == "use":
            return glyphs[0] in {"lianyinxian_zuo", "lianyinxian_you"}
        return elements[0].tag == "line" and attributes.get("stroke-width") == "1.2"
    if len(elements) == 2:
        return len(glyphs) == 1 and glyphs[0] in {"lianyinxian_zuo", "lianyinxian_you"}
    return (
        len(elements) in {3, 4}
        and len(glyphs) == 2
        and set(glyphs) == {"lianyinxian_zuo", "lianyinxian_you"}
    )


def _late_ending_construct_elements(layout: LayoutPage) -> list[SvgElement]:
    elements: list[SvgElement] = []
    endings = [item for item in layout.constructs if item.kind == "ending"]
    ending_groups: dict[str, list[LayoutConstruct]] = {}
    for construct in endings:
        key = construct.construct_id or f"layout-ending:{id(construct)}"
        ending_groups.setdefault(key, []).append(construct)
    for constructs in sorted(
        ending_groups.values(),
        key=lambda group: (
            group[0].start.voice,
            group[0].start.event.span.start.line,
        ),
    ):
        for construct in constructs:
            chain_terminal = _shared_end_ending_chain_terminal(construct, endings)
            elements.extend(
                _construct_element(
                    construct,
                    layout.metrics,
                    ending_chain_terminal_end_x=(
                        chain_terminal.end.x + 1 if chain_terminal is not None else None
                    ),
                )
            )
        label = _ending_label_mark(layout, constructs[0])
        if label is not None:
            elements.extend(_ending_label_element(label))
    return elements


def _shared_end_ending_chain_terminal(
    construct: LayoutConstruct,
    endings: list[LayoutConstruct],
) -> LayoutConstruct | None:
    """Return the terminal ending for a cross-row shared-end chain."""

    if construct.start.line == construct.end.line:
        return None
    current = construct
    seen = {id(construct)}
    while True:
        successor = next(
            (
                candidate
                for candidate in endings
                if id(candidate) not in seen
                and candidate.start.event.index == current.end.event.index
            ),
            None,
        )
        if successor is None:
            return current if current is not construct else None
        seen.add(id(successor))
        current = successor


def _ending_label_mark(layout: LayoutPage, construct: LayoutConstruct) -> LayoutMark | None:
    for mark in layout.marks:
        if mark.placement == "ending-label" and mark.host == construct.start:
            return mark
    return None


def _block_construct_elements_by_event(
    layout: LayoutPage,
) -> dict[int, list[SvgElement]]:
    """Opening and closing braces follow their respective host events."""
    grouped: dict[int, list[SvgElement]] = {}
    last_dsb_inset = 0.0
    for construct in layout.constructs:
        if construct.kind != "block" or construct.start.block in {"bz", "bz-hidden"}:
            continue
        if _is_leading_hidden_dsb_block(layout, construct):
            for host, element in _leading_dsb_brace_elements(layout, construct):
                grouped.setdefault(id(host), []).append(element)
            continue
        host = _block_start_anchor(layout, construct)
        if construct.start.block not in {"dsb", "dsb-hidden"}:
            grouped.setdefault(id(host), []).extend(_construct_element(construct, layout.metrics))
            continue
        # A leading repeat suppresses the opening brace, but can still close.
        if not (host.event.code or "").startswith("|n"):
            x, y, inset = _dsb_brace_geometry(layout, construct, anchor=host)
            last_dsb_inset = inset or last_dsb_inset
            grouped.setdefault(id(host), []).append(_block_brace(construct, "dakuohu_zuo_2", x, y))
        closer, internal = _dsb_close_barline(layout, host)
        if closer is not None and internal:
            grouped.setdefault(id(closer), []).append(
                _block_brace(construct, "dakuohu_you_2", closer.x - last_dsb_inset, closer.y)
            )
    return grouped


def _is_leading_hidden_dsb_block(layout: LayoutPage, construct: LayoutConstruct) -> bool:
    start = construct.start
    block_ids = {item.construct_id for item in layout.constructs if item.kind == "block"}
    has_nested_owner = any(
        construct.construct_id in item.event.construct_ids
        and len(block_ids.intersection(item.event.construct_ids)) > 1
        for item in layout.hidden_events
    )
    return start.block == "dsb-hidden" and not has_nested_owner and not any(
        item.event.span.start.line == start.event.span.start.line
        and item.event.span.end.offset <= start.event.span.start.offset
        for item in layout.events
    )


def _leading_dsb_brace_elements(
    layout: LayoutPage, construct: LayoutConstruct
) -> list[tuple[LayoutEvent, SvgElement]]:
    """Frame the actual overlap, with the system brace owning a leading opening."""
    hidden = sorted(
        (item for item in layout.hidden_events
         if construct.construct_id in item.event.construct_ids
         and item.voice == construct.start.voice and item.line == construct.start.line),
        key=lambda item: item.event.span.start.offset,
    )
    if not hidden:
        return []
    end_offset = max(item.event.span.end.offset for item in hidden)
    targets = sorted(
        (item for item in layout.events
         if item.voice == construct.start.voice
         and item.event.span.start.line == construct.start.event.span.start.line
         and item.event.index >= 0 and item.event.span.start.offset > end_offset),
        key=lambda item: item.event.span.start.offset,
    )
    if not targets:
        return []
    timeline = source_onsets(targets)
    duration = sum((duration_fraction(item.event) for item in hidden), Fraction())
    y = (hidden[0].y + targets[0].y) / 2
    result: list[tuple[LayoutEvent, SvgElement]] = []
    has_system_opening = any(
        brace.line_start <= construct.start.line <= brace.line_end
        for brace in layout.voice_braces
    )
    if not has_system_opening:
        opening = _block_brace(construct, "dakuohu_zuo_2", hidden[0].x - NOTE_WIDTH, y)
        result.append((hidden[0], opening))
    following = next(
        (item for onset, item in timeline
         if onset >= duration and item.event.kind != MusicTokenKind.BARLINE),
        None,
    )
    if following is None:
        return result
    if hidden[-1].event.kind == MusicTokenKind.BARLINE:
        x, host, _ = project_source_onset(duration, MusicTokenKind.BARLINE, timeline)
        x -= NOTE_WIDTH / 2
    else:
        covered = [item for onset, item in timeline
                   if onset < duration and item.event.kind != MusicTokenKind.BARLINE]
        host = following
        x = (covered[-1].x + following.x) / 2 if covered else following.x - NOTE_WIDTH / 2
    closing_barline = next(
        (item for onset, item in timeline
         if onset == duration and item.event.kind == MusicTokenKind.BARLINE),
        None,
    )
    if closing_barline is not None:
        # Keep the brace left of a boundary barline instead of centering both
        # glyphs on the same stream position.
        x = min(x, closing_barline.x - _DSB_CLOSE_BRACE_BARLINE_CLEARANCE)
    result.append((host, _block_brace(construct, "dakuohu_you_2", x, y)))
    return result


def _dsb_brace_geometry(
    layout: LayoutPage, construct: LayoutConstruct, *, anchor: LayoutEvent | None = None,
) -> tuple[float, float, float]:
    """Return the opening-brace x, its y, and the brace inset for a DSB block.

    The brace inset is projected from the source block start and anchor
    barline.  Ordinary and extension-ended blocks use the decoded 4/11 and
    -4/7 projection ratios respectively; this preserves the source span's
    width when hidden content is laid out separately. Anchors whose code starts
    with ``|n`` carry no opening brace at all.
    """
    if anchor is None:
        anchor = _block_start_anchor(layout, construct)
    delta = construct.start.x - anchor.x
    if construct.end.event.kind == MusicTokenKind.EXTENSION:
        left_x = anchor.x - delta * (4 / 7)
    else:
        left_x = anchor.x + delta * (4 / 11)
    return left_x, anchor.y, abs(left_x - anchor.x)


def _block_start_anchor(layout: LayoutPage, construct: LayoutConstruct) -> LayoutEvent:
    if construct.start in layout.events:
        return construct.start
    start_span = construct.start.event.span.start
    candidates = [
        item
        for item in layout.events
        if item.event.span.start.line == start_span.line
        and item.event.span.end.column <= start_span.column
    ]
    if candidates:
        return max(candidates, key=lambda item: item.event.span.end.column)
    return construct.end


def _voice_caption_elements(layout: LayoutPage) -> list[SvgElement]:
    """Right-aligned voice labels for brace-run lines (empty when unlabeled)."""
    elements: list[SvgElement] = []
    for caption in layout.voice_captions:
        elements.append(
            _text_element(
                x=_format_reference_number(caption.x),
                y=_format_reference_number(caption.y),
                text=caption.text,
                layer="construct",
                extra_attrs=(
                    ("dy", _caption_dy(layout.metrics.lyric_size)),
                    ("text-anchor", "end"),
                    ("fill", "#101010"),
                    ("font-size", str(layout.metrics.lyric_size)),
                    ("font-family", layout.metrics.lyric_font),
                ),
            )
        )
    return elements

def _caption_dy(font_size: int) -> str:
    text = format(Decimal("0.3355") * font_size, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text

def _voice_brace_elements(brace: LayoutVoiceBrace) -> list[SvgElement]:
    elements = [
        _use_element(
            glyph, x=_format_reference_number(brace.x), y=_format_reference_number(y),
            layer="construct", extra_attrs=(("data-construct", "voice-brace"),),
        )
        for glyph, y in (("shengbufu_shang", brace.y_top), ("shengbufu_xia", brace.y_bottom))
    ]
    for dx, dy, width in ((25.5, 6.5, 4), (21, 8, 2)):
        elements.append(_line_element(
            x1=brace.x - dx, y1=brace.y_top - dy, x2=brace.x - dx, y2=brace.y_bottom + dy,
            source_event_index=None, data_construct="voice-connector", stroke_width=width,
        ))
    return elements

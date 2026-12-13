"""Source-derived event glyph, code, and audio rendering policy."""

from __future__ import annotations

from octopus.normalization.types import DurationValue, MusicEvent
from octopus.render.core.glyphs import event_to_glyph_id
from octopus.render.core.layout_types import LayoutEvent, LayoutPage

from ...parser.ast import MusicTokenKind

_DSB = {"dsb-hidden", "dsb-hidden-tail"}
_PITCHES = {MusicTokenKind.NOTE, MusicTokenKind.REST, MusicTokenKind.RHYTHM_NOTE}


def dsb_close_barline(layout: LayoutPage, anchor: LayoutEvent) -> tuple[LayoutEvent | None, bool]:
    """Find the last DSB tail after the anchor and whether a later bar follows."""

    def position(item: LayoutEvent) -> tuple[int, int]:
        return item.slot, item.event.index

    bars = [
        i
        for i in (*layout.events, *layout.hidden_events)
        if i.voice == anchor.voice
        and i.line == anchor.line
        and i.event.kind == MusicTokenKind.BARLINE
    ]
    closer = max((i for i in bars if i.block == "dsb-tail"), key=position, default=None)
    if closer is None or position(closer) <= position(anchor):
        return None, False
    return closer, closer is not max(bars, key=position)


def is_hidden_block_endpoint_barline(layout: LayoutPage, item: LayoutEvent) -> bool:
    event = item.event
    if (
        item.block not in _DSB
        or event.kind != MusicTokenKind.BARLINE
        or not has_construct_role(event, "block", "end")
    ):
        return False
    for c in layout.constructs:
        if c.kind == "block" and c.construct_id in event.construct_ids:
            closer, internal = dsb_close_barline(layout, c.start)
            return (
                internal
                and closer is not None
                and closer.line == item.line
                and closer.slot == item.stream_slot
            )
    return False


def effective_event_audio(
    layout: LayoutPage,
    item: LayoutEvent,
    previous_musical_by_event_id: dict[int, LayoutEvent | None],
) -> str | None:
    """A hidden voice sounds independently unless a tie or visible echo owns it."""
    e = item.event
    if item.block in _DSB:
        if is_hidden_internal_tie_end(layout, item) or is_hidden_slur_echoed_visibly(layout, item):
            return "0"
        return pitch_audio(e) if e.pitch is not None and e.audio == "0" else e.audio
    if e.audio == "0" and (
        is_dotted_overlapping_tie_continuation(item) or _replayed_tie(layout, item)
    ):
        return pitch_audio(e)
    prior = previous_musical_by_event_id.get(id(item))
    if prior and _continues_pitch(prior.event, e):
        return "0"
    return e.audio


def _continues_pitch(prev: MusicEvent, e: MusicEvent) -> bool:
    if (prev.pitch, prev.octave) != (e.pitch, e.octave):
        return False
    if (
        ")" in e.code
        and prev.span.start.line == e.span.start.line
        and has_construct_role(e, "bracket", "inside")
    ):
        return True
    endings = construct_ids_for_role(e, "tuplet", "end")
    if endings and endings & construct_ids_for_role(prev, "tuplet", "inside"):
        return True
    return (
        e.pitch is not None
        and e.audio not in {None, "", "0"}
        and e.kind == prev.kind
        and has_construct_role(e, "slur", "end")
    )


def pitch_audio(event: MusicEvent) -> str:
    if event.pitch is None:
        return event.audio or ""
    suffix = "'" * event.octave if event.octave > 0 else "," * abs(event.octave)
    return f"{event.pitch}{suffix}"


def _hidden_end(layout: LayoutPage, line: int) -> int | None:
    return max(
        (
            h.event.span.end.column
            for h in layout.hidden_events
            if h.block in _DSB and h.event.span.start.line == line
        ),
        default=None,
    )


def _same_note(a: MusicEvent, b: MusicEvent) -> bool:
    return a.kind == b.kind and a.pitch == b.pitch and a.octave == b.octave


def _replayed_tie(layout: LayoutPage, item: LayoutEvent) -> bool:
    e = item.event
    ends = construct_ids_for_role(e, "tie", "end")
    visible = ends | construct_ids_for_role(e, "tie", "single")
    if not visible:
        return False
    line = e.span.start.line
    end = _hidden_end(layout, line)
    if end is None or e.span.start.column <= end:
        return False
    hidden = [
        h
        for h in layout.hidden_events
        if h.block in _DSB and h.voice == item.voice and h.event.span.start.line == line
    ]
    if has_construct_role(e, "slur", "inside"):
        return bool(ends) and not any(
            _same_note(h.event, e) and has_construct_role(h.event, "tie", "end") for h in hidden
        )
    # Outside a slur only replaying a hidden rhythm can restart a tied note.
    return e.pitch is not None and any(
        _tie_rhythm(layout.events, v) == _tie_rhythm(hidden, t)
        for v in visible
        for h in hidden
        for t in construct_ids_for_role(h.event, "tie", "end")
    )


def _tie_rhythm(
    events: list[LayoutEvent],
    construct_id: str,
) -> tuple[tuple[MusicTokenKind, DurationValue | None], ...]:
    """Compare a local tie's note durations, extensions and barlines across voices."""
    return tuple(
        (item.event.kind, item.event.duration)
        for item in events
        if construct_id in item.event.construct_ids
    )


def is_hidden_internal_tie_end(layout: LayoutPage, item: LayoutEvent) -> bool:
    if not has_construct_role(item.event, "tie", "end"):
        return False
    if not (
        has_construct_role(item.event, "slur", "inside")
        or has_construct_role(item.event, "bracket", "inside")
    ):
        return False
    tie_ids = construct_ids_for_role(item.event, "tie", "end")
    return any(
        candidate.block == item.block
        and bool(tie_ids & construct_ids_for_role(candidate.event, "tie", "start"))
        for candidate in layout.hidden_events
    )


def is_hidden_slur_echoed_visibly(layout: LayoutPage, item: LayoutEvent) -> bool:
    event = item.event
    if (
        not has_construct_role(event, "slur", "end")
        or has_construct_role(event, "tie", "end")
        or event.pitch is None
        or event.duration_slashes != 1
    ):
        return False
    source_line = event.span.start.line
    end = _hidden_end(layout, source_line)
    if end is None:
        return False
    visible = min(
        (
            i.event
            for i in layout.events
            if i.voice == item.voice
            and i.event.span.start.line == source_line
            and i.event.span.start.column > end
            and _same_note(event, i.event)
        ),
        key=lambda e: e.span.start.column,
        default=None,
    )
    if visible is None:
        return False
    return not any(
        has_construct_role(visible, kind, role)
        for kind in ("tie", "slur")
        for role in ("start", "inside", "end", "single")
    )


def is_dotted_overlapping_tie_continuation(item: LayoutEvent) -> bool:
    event = item.event
    return event.duration_dots > 0 and len(construct_ids_for_role(event, "tie", "inside")) >= 2


def construct_ids_for_role(event: MusicEvent, kind: str, role: str) -> set[str]:
    return {
        value.rsplit(":", 1)[0]
        for value in event.construct_roles
        if f":{kind}:" in value and value.endswith(f":{role}")
    }


def previous_visible_musical_by_layout_event(
    layout: LayoutPage,
) -> dict[int, LayoutEvent | None]:
    previous_by_voice: dict[int, LayoutEvent | None] = {}
    result: dict[int, LayoutEvent | None] = {}
    for item in layout.events:
        result[id(item)] = previous_by_voice.get(item.voice)
        if item.event.kind == MusicTokenKind.EXTENSION:
            previous_by_voice[item.voice] = None
            continue
        if item.event.kind in _PITCHES:
            previous_by_voice[item.voice] = item
    return result


def has_construct_role(event: MusicEvent, kind: str, role: str) -> bool:
    return any(
        part.endswith(f":{kind}:{role}") or f":{kind}:" in part and part.endswith(f":{role}")
        for part in event.construct_roles
    )


def event_glyph_id(layout: LayoutPage, item: LayoutEvent) -> str | None:
    event = item.event
    if item.block in {"bz", "bz-hidden"}:
        if event.kind in _PITCHES:
            pitch = event.pitch if event.pitch is not None else 0
            digit = "x" if event.kind == MusicTokenKind.RHYTHM_NOTE else str(pitch)
            return f"shuzi_{layout.metrics.note_font}_bian_{digit}"
        if event.kind == MusicTokenKind.BARLINE:
            return "xiaojiexian"
    if item.block == "dsb-hidden-tail" and event.kind == MusicTokenKind.BARLINE:
        return "xiaojiexian_weibu"
    if item.block in {"bz-placeholder", "dsb-placeholder"}:
        return "shuzi_b_"
    return event_to_glyph_id(
        event.kind,
        event.pitch,
        event.code,
        font_style=layout.metrics.note_font,
        source_code=event.source_code,
    )


def event_render_code(layout: LayoutPage, item: LayoutEvent) -> str:
    if (
        item.block in {"bz", "bz-tail", "dsb", "dsb-tail"}
        and item.event.kind == MusicTokenKind.BARLINE
    ):
        return ""
    code = item.event.code
    if item.block in _DSB:
        code = code_with_hidden_annotation(layout, item, code)
        code = code_with_suppressed_hidden_slur_start(layout, item, code)
    return code


def code_with_hidden_annotation(layout: LayoutPage, item: LayoutEvent, code: str) -> str:
    for mark in layout.marks:
        if mark.host == item and mark.event.kind == MusicTokenKind.ANNOTATION:
            return f"{code}{mark.event.raw}"
    return code


def code_with_suppressed_hidden_slur_start(
    layout: LayoutPage,
    item: LayoutEvent,
    code: str,
) -> str:
    previous_item = _hidden_neighbor(layout, item, -1)
    if previous_item is None:
        return code
    if not is_suppressed_dsb_hidden_slur_rest(layout, previous_item):
        return code
    if "(" in code:
        return code
    return f"{code[:1]}({code[1:]}"


def is_suppressed_dsb_hidden_slur_rest(layout: LayoutPage, item: LayoutEvent) -> bool:
    if item.block != "dsb-hidden" or item.event.kind != MusicTokenKind.HIDDEN_REST:
        return False
    if not item.event.code.startswith("8"):
        return False
    next_item = _hidden_neighbor(layout, item, 1)
    return (
        next_item is not None
        and next_item.event.kind == MusicTokenKind.NOTE
        and (
            has_construct_role(item.event, "slur", "start")
            or has_construct_role(next_item.event, "slur", "start")
            or "(" in next_item.event.code
        )
    )


def _hidden_neighbor(layout: LayoutPage, item: LayoutEvent, direction: int) -> LayoutEvent | None:
    start = item.event.span.start

    def distance(h: LayoutEvent) -> int:
        return direction * (h.event.span.start.offset - start.offset)

    return min(
        (
            h
            for h in layout.hidden_events
            if h.block == item.block and h.event.span.start.line == start.line and distance(h) > 0
        ),
        key=distance,
        default=None,
    )


__all__ = [name for name in globals() if not name.startswith("_")]

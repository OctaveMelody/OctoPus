"""Voice-brace geometry and voice captions for multi-voice systems."""

from __future__ import annotations

import re
from itertools import groupby

from octopus.normalization.types import SystemModel
from octopus.render.core.layout_types import (
    LayoutEvent,
    LayoutPage,
    LayoutVoiceBrace,
    LayoutVoiceCaption,
)

from ...parser.ast import MusicTokenKind

# A barline followed by a postfix accidental pulls the brace left by five
# natural units; captions remain on the unshifted system anchor.
VOICE_BRACE_ACCIDENTAL_INDENT = 5.0
_POSTFIX_ACCIDENTAL_RE = re.compile(r"[0-9][#$=]")


def collect_voice_braces(
    layout: LayoutPage,
    system: SystemModel,
    system_events: list[LayoutEvent],
    system_left: float,
) -> None:
    """Draw each contiguous numbered group from the first event of each row."""
    rows: dict[int, LayoutEvent] = {}
    scales: dict[int, float | None] = {}
    for item in system_events:
        if item.voice >= len(system.voices):
            continue
        scales.setdefault(item.line, item.projection_scale)
        if system.voices[item.voice].voice:
            rows.setdefault(item.line, item)
    if len(rows) < 2:
        return
    indent = VOICE_BRACE_ACCIDENTAL_INDENT * (_accidental_indent_scale(system_events, scales) or 0)
    groups = {row.source_line: group.index for group in system.voice_groups for row in group.rows}

    def group_key(pair: tuple[int, int]) -> tuple[int, int | None]:
        # A gap between visual rows starts a new run even in the same source group.
        index, line = pair
        return line - index, groups.get(rows[line].event.span.start.line)

    for _, members in groupby(enumerate(sorted(rows)), group_key):
        run = [rows[line] for _, line in members]
        top, bottom = run[0], run[-1]
        if len(run) < 2:
            continue
        anchor = min(system_left, min(i.x for i in run))
        brace_x = anchor - indent
        for mark in layout.marks:
            host = mark.host
            if (
                top.line <= host.line <= bottom.line
                and host.event.kind == MusicTokenKind.BARLINE and "sbf" in mark.event.decorations
            ):
                anchor = next((
                    i.x for i in system_events
                    if i.voice == host.voice and i.line == host.line and i.slot > host.slot
                ), 1.0)
                brace_x = anchor
                break
        brace = LayoutVoiceBrace(brace_x, top.y, bottom.y, top.line, bottom.line)
        layout.voice_braces.append(brace)
        for item in run:
            names = dict(system.voices[item.voice].line_names)
            name = names.get(item.event.span.start.line, "")
            layout.voice_captions.append(LayoutVoiceCaption(
                anchor - 35, item.y, name, item.voice, item.line,
            ))


def _accidental_indent_scale(
    system_events: list[LayoutEvent],
    scale_by_line: dict[int, float | None],
) -> float | None:
    """Return the projection scale for a qualifying first content token."""
    first_content_seen: set[int] = set()
    barline_seen: set[int] = set()
    for event in system_events:
        line = event.line
        if line in first_content_seen:
            continue
        if event.event.kind is MusicTokenKind.BARLINE:
            barline_seen.add(line)
            continue
        first_content_seen.add(line)
        if (
            event.event.kind is not MusicTokenKind.NOTE
            or line not in barline_seen
            or not _POSTFIX_ACCIDENTAL_RE.search(event.event.raw)
        ):
            continue
        scale = scale_by_line.get(line)
        return scale if scale is not None else next(
            (value for value in scale_by_line.values() if value is not None),
            None,
        )
    return None


__all__ = ["collect_voice_braces"]

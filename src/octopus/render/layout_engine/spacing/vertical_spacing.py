"""Multi-voice vertical spacing and transition policy."""

from __future__ import annotations

from octopus.normalization.types import MusicEvent, SystemModel
from octopus.parser.ast import MusicTokenKind as Kind
from octopus.render.core.layout_types import PageMetrics
from octopus.render.layout_engine.profiles import SystemEntranceProfile, SystemTransitionProfile

from .system_spacing import (
    DSB_INCOMING_CLEARANCE,
    REPEAT_ENDING_CLEARANCE,
    lyrics_have_annotations,
    lyrics_have_extensions,
    multi_voice_lyrics_between,
    multi_voice_source_line_has_repeat_ending,
    system_height,
    system_incoming_block_clearance,
)

TERMINAL_MARK_CLEARANCE = 12.0
DSB_BRACKET_OVERLAP = 4.0
_BRACKET_GAP = REPEAT_ENDING_CLEARANCE - DSB_BRACKET_OVERLAP


def _events(system: SystemModel, line: int) -> list[MusicEvent]:
    return [e for v in system.voices for e in v.events if e.span.start.line == line]


def _terminals(events: list[MusicEvent]) -> set[Kind]:
    return {e.kind for e in events if e.kind != Kind.BARLINE and e.code.endswith("!")}


def _has_dsb(system: SystemModel, line: int | None = None) -> bool:
    return any(
        c.kind == "block"
        and c.value == "dsb"
        and (line is None or c.source_span.start.line <= line <= c.source_span.end.line)
        for v in system.voices
        for c in v.constructs
    )


def _follows_empty_verse(system: SystemModel, line: int) -> bool:
    if line not in system.music_line_numbers:
        return False
    previous = max((n for n in system.music_line_numbers if n < line), default=None)
    if previous is None:
        return False
    lyrics = multi_voice_lyrics_between(system, previous, line)
    return bool(lyrics) and not any(ly.tokens for ly in lyrics)


def multi_voice_row_gap(
    system: SystemModel, metrics: PageMetrics, start_line: int, end_line: int
) -> float:
    lyrics = multi_voice_lyrics_between(system, start_line, end_line)
    incoming = multi_voice_source_line_has_repeat_ending(system, end_line)
    base = system_height(
        metrics,
        len(lyrics),
        has_annotation=lyrics_have_annotations(lyrics),
        has_extension=lyrics_have_extensions(lyrics),
        has_repeat_ending=multi_voice_source_line_has_repeat_ending(system, start_line),
        incoming_repeat_ending=incoming,
        single_voice=True,
        minimum_height=0.0,
        include_multi_verse_gap=False,
    )
    dsb = _has_dsb(system, end_line)
    base += DSB_INCOMING_CLEARANCE * (_has_dsb(system, start_line) + dsb)
    if dsb and incoming:
        base += _BRACKET_GAP
    events = _events(system, end_line)
    kinds = _terminals(events)
    if Kind.HIDDEN_REST in kinds and end_line != min(system.music_line_numbers, default=end_line):
        base += TERMINAL_MARK_CLEARANCE
    visible = kinds - {Kind.HIDDEN_REST}
    if not visible or (visible == {Kind.EXTENSION} and _has_dsb(system)):
        return base
    if lyrics and not any(line.tokens for line in lyrics):
        return base
    gap = TERMINAL_MARK_CLEARANCE
    if _follows_empty_verse(system, start_line):
        above = max((e.octave for e in _events(system, start_line)), default=0)
        if above > max((e.octave for e in events), default=0):
            gap -= DSB_BRACKET_OVERLAP
    return base + gap


def _is_empty_lyric_system(system: SystemModel | None) -> bool:
    if system is None or system.music_line_numbers:
        return False
    lyrics = [line for voice in system.voices for line in voice.lyrics]
    return bool(lyrics) and not any(line.tokens for line in lyrics)


def _incoming(system: SystemModel | None) -> tuple[float, float, float]:
    """Separate ordinary bracket space, hidden bar overlap and hidden-rest headroom."""
    if system is None or not system.music_line_numbers:
        return 0.0, 0.0, 0.0
    first = min(system.music_line_numbers)
    dsb = _has_dsb(system, first)
    bracket = hidden = False
    for voice in system.voices:
        hidden_bars = {event.index for event in voice.events if event.code.startswith("|n")}
        for c in voice.constructs:
            span = c.source_span
            if c.kind != "bracket" or not span.start.line <= first <= span.end.line:
                continue
            if c.start_event_index in hidden_bars:
                hidden |= dsb and span.start.line == first
            elif c.ending_is_first_segment and c.ending_reserves_clearance:
                bracket = True
    head = DSB_INCOMING_CLEARANCE if dsb else 0.0
    if bracket:
        head += _BRACKET_GAP if dsb else REPEAT_ENDING_CLEARANCE
    sentinel = Kind.HIDDEN_REST in _terminals(_events(system, first))
    return head, _BRACKET_GAP if hidden else 0.0, TERMINAL_MARK_CLEARANCE if sentinel else 0.0


def multi_voice_tail_height(
    system: SystemModel, metrics: PageMetrics, next_system: SystemModel | None = None
) -> float:
    if not system.music_line_numbers:
        return system_height(metrics, 0, single_voice=False)
    outgoing = _system_outgoing_dsb_clearance(system)
    if _is_empty_lyric_system(next_system):
        return outgoing
    last = max(system.music_line_numbers)
    lyrics = multi_voice_lyrics_between(system, last, None)
    annotated = lyrics_have_annotations(lyrics)
    single = next_system is not None and len(next_system.voices) == 1
    height = system_height(
        metrics,
        len(lyrics),
        has_annotation=annotated,
        has_extension=lyrics_have_extensions(lyrics),
        has_repeat_ending=multi_voice_source_line_has_repeat_ending(system, last),
        single_voice=True,
        minimum_height=0.0,
        include_multi_verse_gap=not single,
    )
    if single:
        height += system_incoming_block_clearance(next_system)
    elif not annotated and not any("ykh" in e.decorations for e in _events(system, last)):
        # A hook or annotated verse already supplies the staff separation.
        height += metrics.height_shengbu
    return SystemTransitionProfile(height, *_incoming(next_system), outgoing).total_height


def multi_voice_leading_clearance(system: SystemModel) -> float:
    if len(system.voices) < 2 or not system.music_line_numbers:
        return 0.0
    return SystemEntranceProfile(
        _incoming(system)[0], multi_voice_terminal_mark_clearance(system)
    ).page_leading_clearance


def multi_voice_terminal_mark_clearance(
    system: SystemModel, *, previous_system: SystemModel | None = None
) -> float:
    if (
        len(system.voices) < 2
        or not system.music_line_numbers
        or _is_empty_lyric_system(previous_system)
    ):
        return 0.0
    visible = _terminals(_events(system, min(system.music_line_numbers))) - {Kind.HIDDEN_REST}
    return TERMINAL_MARK_CLEARANCE if visible else 0.0


def _multi_voice_dsb_terminal_gap_count(system: SystemModel) -> int:
    if not _has_dsb(system):
        return 0
    return sum(
        _terminals(_events(system, line)) - {Kind.HIDDEN_REST} == {Kind.EXTENSION}
        for line in sorted(system.music_line_numbers)[1:]
    )


def _system_outgoing_dsb_clearance(system: SystemModel) -> float:
    if system.music_line_numbers and _has_dsb(system, max(system.music_line_numbers)):
        return DSB_INCOMING_CLEARANCE
    return 0.0


def _system_incoming_dsb_clearance(system: SystemModel | None) -> float:
    if system and system.music_line_numbers and _has_dsb(system, min(system.music_line_numbers)):
        return DSB_INCOMING_CLEARANCE
    return 0.0


__all__ = [
    "_multi_voice_dsb_terminal_gap_count",
    "_system_incoming_dsb_clearance",
    "_system_outgoing_dsb_clearance",
    "multi_voice_leading_clearance",
    "multi_voice_row_gap",
    "multi_voice_tail_height",
    "multi_voice_terminal_mark_clearance",
]

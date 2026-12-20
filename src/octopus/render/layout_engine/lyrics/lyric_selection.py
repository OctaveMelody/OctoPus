"""Pure source-line and lyric-profile selection policies for layout."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from itertools import groupby

from octopus.normalization.types import LyricLineModel, MusicEvent
from octopus.parser.ast import LyricTokenKind, MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent


def source_line_groups(events: Sequence[MusicEvent]) -> list[list[MusicEvent]]:
    return [list(group) for _, group in groupby(events, key=lambda e: e.span.start.line)]


def associate_lyrics(
    music_line_numbers: Sequence[int],
    lyrics: Sequence[LyricLineModel],
    *,
    allow_leading: bool = False,
) -> dict[int, list[LyricLineModel]]:
    result: dict[int, list[LyricLineModel]] = {}
    music_lines = sorted(set(music_line_numbers))

    # Only lyrics owned by an explicit voice may precede its first music line.
    if allow_leading and len(music_lines) == 1:
        return {music_lines[0]: list(lyrics)}
    for lyric in lyrics:
        line = lyric.span.start.line
        owner = next((n for n in reversed(music_lines) if n < line), None)
        if owner is None and allow_leading:
            owner = next((n for n in music_lines if n > line), None)
        if owner is not None:
            result.setdefault(owner, []).append(lyric)
    return result


def legacy_intrinsic_source_lines(
    lyrics_by_music_line: dict[int, list[LyricLineModel]],
) -> frozenset[int]:
    result: set[int] = set()
    for source_line, lyric_lines in lyrics_by_music_line.items():
        visible_lines = [line for line in lyric_lines if line.tokens]
        if visible_lines and all(is_supported_legacy_lyric_line(line) for line in visible_lines):
            result.add(source_line)
    return frozenset(result)


def numbered_lyric_source_lines(
    lyrics_by_music_line: dict[int, list[LyricLineModel]],
) -> frozenset[int]:
    return frozenset(
        source_line
        for source_line, lyric_lines in lyrics_by_music_line.items()
        if len(lyric_lines) >= 2
        and any(
            token.kind == LyricTokenKind.ANNOTATION
            and (label := token.raw.strip('"')).endswith(".")
            and label[:-1].isdigit()
            for line in lyric_lines
            for token in line.tokens
        )
        and any(
            token.kind == LyricTokenKind.TEXT
            and any(
                unicodedata.east_asian_width(character) in {"W", "F"} for character in token.raw
            )
            for line in lyric_lines
            for token in line.tokens
        )
    )


def intrinsic_lines(
    events: Sequence[LayoutEvent],
    lyrics: dict[int, list[LyricLineModel]],
    *,
    single: bool,
    default_left: bool,
    include_lyricless: bool,
) -> frozenset[int]:
    """Choose base lines, extend through closing hooks, then admit solo sentinels."""
    rows = _source_rows(events)
    selected = frozenset[int]()
    if single or default_left:
        selected = legacy_intrinsic_source_lines(lyrics)
    elif len(rows) == 1 and events[-1].event.code == "|j":
        selected = frozenset(rows)
    selected = _interior_lines(selected, rows, events, include_lyricless)
    result = set(selected)
    closer = None
    for line in sorted(rows, reverse=True):
        row = rows[line]
        marks = {mark for item in row for mark in item.event.decorations}
        if closer is not None and line in selected and "zkh" in marks and "ykh" not in marks:
            result.update(n for n in rows if line < n <= closer)
        if any(
            "ykh" in item.event.decorations
            and item.event.kind in {MusicTokenKind.EXTENSION, MusicTokenKind.HIDDEN_REST}
            for item in row
        ):
            closer = line
        if single and _terminal_sentinel(row, lyrics.get(line, ())):
            result.add(line)
    return frozenset(result)


def _interior_lines(
    lyric_source_lines: frozenset[int],
    rows: dict[int, list[LayoutEvent]],
    events: Sequence[LayoutEvent],
    include_lyricless: bool,
) -> frozenset[int]:
    if not lyric_source_lines:
        if include_lyricless or not events:
            return frozenset(rows)
        first = events[0].event
        opens = "zkh" in first.decorations
        closers = {item.event.span.start.line for item in events if "ykh" in item.event.decorations}
        if first.duration_slashes and opens and closers - {first.span.start.line}:
            return frozenset(rows)
        if len(rows) == 1 and (
            opens or (closers and any("zkh" in item.event.decorations for item in events))
        ):
            return frozenset(rows)
        return lyric_source_lines
    first_line, last_line = min(lyric_source_lines), max(lyric_source_lines)
    result = lyric_source_lines | {line for line in rows if first_line < line < last_line}
    preceding = {line for line in rows if line < first_line}
    if include_lyricless:
        return result | preceding
    if preceding:
        pickup = max(preceding)
        if "zkh" in rows[pickup][0].event.decorations:
            return result | {pickup}
    return result


def _source_rows(events: Sequence[LayoutEvent]) -> dict[int, list[LayoutEvent]]:
    rows: dict[int, list[LayoutEvent]] = {}
    for item in events:
        rows.setdefault(item.event.span.start.line, []).append(item)
    return rows


def _terminal_sentinel(row: list[LayoutEvent], lyrics: Sequence[LyricLineModel]) -> bool:
    if len(row) < 2 or any(line.tokens for line in lyrics):
        return False
    terminal, closing = row[-2].event, row[-1].event
    return (
        terminal.kind == MusicTokenKind.HIDDEN_REST
        and terminal.pitch == 8 and terminal.duration is None
        and "ykh" in terminal.decorations
        and closing.kind == MusicTokenKind.BARLINE and closing.code == "|"
    )


def is_supported_legacy_lyric_line(line: LyricLineModel) -> bool:
    text_tokens = [token for token in line.tokens if token.kind == LyricTokenKind.TEXT]
    return bool(text_tokens) and all(
        token.raw.isascii()
        or (len(token.raw) == 1 and unicodedata.east_asian_width(token.raw) in {"W", "F"})
        for token in text_tokens
    )


def fixed_lyric_connector_positions(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> frozenset[int]:
    result: set[int] = set()
    for index, item in enumerate(row[:-1]):
        if index == 0 or row[index + 1].event.kind != MusicTokenKind.BARLINE:
            continue
        previous = row[index - 1]
        texts = lyric_text_by_event.get((previous.event.span.start.line, previous.event.index), ())
        if (
            item.event.duration_dots
            and ")" in item.event.code
            and "(" in previous.event.code
            and len(texts) >= 2
            and all(text.endswith(("，", "。", "！", "？", "、", "；", "：")) for text in texts)
        ):
            result.add(index)
    return frozenset(result)


__all__ = [
    "associate_lyrics",
    "fixed_lyric_connector_positions",
    "intrinsic_lines",
    "is_supported_legacy_lyric_line",
    "legacy_intrinsic_source_lines",
    "numbered_lyric_source_lines",
    "source_line_groups",
]

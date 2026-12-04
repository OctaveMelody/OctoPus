"""Assemble parsed source lines into pages, systems, and voice streams."""

from __future__ import annotations

from octopus.normalization.builders import _PageBuilder, _SystemBuilder
from octopus.normalization.events import _normalize_lyric_line, _normalize_music_token_stream
from octopus.normalization.topology import derive_voice_groups as _derive_voice_groups
from octopus.parser.ast import (
    BlankLine,
    HeaderLine,
    LyricLine,
    MusicLine,
    PageBreakLine,
    ScoreDocument,
)


def _build_pages(document: ScoreDocument) -> list[_PageBuilder]:
    page = _PageBuilder(1)
    pages = [page]
    rows: list[MusicLine | LyricLine] = []

    def flush_system() -> None:
        if rows:
            page.systems.append(_build_system(len(page.systems) + 1, rows, page.index))
            rows.clear()

    for line in document.lines:
        if isinstance(line, PageBreakLine):
            flush_system()
            page = _PageBuilder(len(pages) + 1)
            pages.append(page)
            continue
        page.add_span(line.span)
        if isinstance(line, BlankLine) or (isinstance(line, HeaderLine) and line.prefix == "P"):
            flush_system()
        elif isinstance(line, (MusicLine, LyricLine)):
            rows.append(line)
    flush_system()
    return pages


def _build_system(
    index: int, lines: list[MusicLine | LyricLine], page_index: int
) -> _SystemBuilder:
    system = _SystemBuilder(index=index)
    music_by_voice: dict[int, list[MusicLine]] = {}
    for line in lines:
        if isinstance(line, MusicLine):
            music_by_voice.setdefault(line.voice, []).append(line)
    sole_music_voice = next(iter(music_by_voice)) if len(music_by_voice) == 1 else None
    most_recent_music_voice: int | None = None
    for line in lines:
        system.add_span(line.span)
        if isinstance(line, MusicLine):
            most_recent_music_voice = line.voice
            system.music_line_numbers.append(line.span.start.line)
            voice = system.voice(line.voice)
            voice.music_line_numbers.append(line.span.start.line)
            voice.add_span(line.span)
            if line.voice_name:
                if voice.name is None:
                    voice.name = line.voice_name
                if line.voice_name not in voice.declared_names:
                    voice.declared_names.append(line.voice_name)
                voice.line_names[line.span.start.line] = line.voice_name
        else:
            system.lyric_line_numbers.append(line.span.start.line)
            lyric_voice: int = line.voice
            if lyric_voice == 0 and 0 not in music_by_voice:
                lyric_voice = sole_music_voice or most_recent_music_voice or 0
            voice = system.voice(lyric_voice)
            voice.lyric_line_numbers.append(line.span.start.line)
            voice.add_span(line.span)
            voice.lyrics.append(_normalize_lyric_line(line, voice=lyric_voice))
    for number, music_lines in music_by_voice.items():
        voice = system.voice(number)
        tokens = tuple(token for line in music_lines for token in line.tokens)
        voice.events, voice.constructs = _normalize_music_token_stream(tokens, f"s{index}v{number}")
    system.voice_groups = _derive_voice_groups(page_index, index, lines)
    return system

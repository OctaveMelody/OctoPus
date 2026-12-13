"""Lyric association, normalization, and token alignment."""

from __future__ import annotations

import unicodedata

from octopus.normalization.types import LyricLineModel, SystemModel
from octopus.parser.ast import LyricTokenKind, MusicTokenKind
from octopus.parser.source import SourceSpan
from octopus.render.core.layout_types import (
    LayoutEvent,
    LayoutHeader,
    LayoutLyric,
    LayoutPage,
    PageMetrics,
)
from octopus.render.layout_engine.annotation_placement import annotation_text as _annotation_text
from octopus.render.layout_engine.annotation_placement import (
    fixup_annotation_x as _fixup_annotation_x,
)

from .lyrics_placement import (
    _append_empty_lyric_placeholders,
    _floating_punctuation_x,
    _host_lyric,
    _next_token_is_extend,
    _skip_implicit_hidden_placeholders,
    _text_attaches_to_previous_ascii_lyric,
    _text_gets_leading_space,
    _verse_y,
)


def _layout_lyrics(
    layout: LayoutPage,
    system: SystemModel,
    system_line_start: int,
    system_rows: int,
    associations: dict[int, list[LyricLineModel]],
) -> None:
    source_voice_owner_by_line = _single_voice_owner_by_line(system)
    by_source_line: dict[int, list[LayoutEvent]] = {}
    for event in layout.events:
        if system_line_start <= event.line < system_line_start + system_rows:
            by_source_line.setdefault(event.event.span.start.line, []).append(event)
    for source_line, lyrics in associations.items():
        line_events = by_source_line.get(source_line, [])
        # Start at the bottom row, then use only this verse's visible lyric hosts.
        # An unlyricized DSB passage must not lower lyrics on ordinary notes later.
        bottom_row_y = max((event.y for event in line_events), default=0.0)
        events_by_address = {event.address.notepos: event for event in line_events}
        hosts = _lyric_consumable_events(line_events)
        for lyric_index, lyric_line in enumerate(lyrics, start=1):
            lyric_start = len(layout.lyrics)
            _layout_lyric_line(
                layout,
                lyric_line,
                bottom_row_y,
                lyric_index,
                hosts,
                source_voice_owner=source_voice_owner_by_line.get(source_line),
            )
            rendered = layout.lyrics[lyric_start:]
            host_y = [
                events_by_address[address].y
                for lyric in rendered
                if lyric.text
                and (address := lyric.cipos or lyric.anchor_cipos) is not None
                and address in events_by_address
            ]
            if host_y:
                offset = max(host_y) - bottom_row_y
                for lyric in rendered:
                    lyric.y += offset


def _legacy_lyric_text_by_event(
    metrics: PageMetrics,
    header: LayoutHeader,
    events: list[LayoutEvent],
    lyrics_by_music_line: dict[int, list[LyricLineModel]],
    *,
    append_floating_punctuation: bool = True,
    gaps: dict[tuple[int, int], int] | None = None,
    source_voice_owner_by_line: dict[int, int] | None = None,
) -> dict[tuple[int, int], tuple[str, ...]]:
    """Map music events to their rendered lyric text.

    ``append_floating_punctuation`` keeps the legacy behaviour of folding a
    punctuation mark that renders as its own element (no ``~`` join) into the
    previous event's stored text — dotted-reserve and cross-row-hook
    predicates rely on seeing it there.  The shared-grid path passes
    ``False``: the reference counts only the syllable's first rendered
    element for spacing, so a floating mark must not inflate the grid's
    lyric overflow (oracle-verified 2026-08-23).
    """
    scratch = LayoutPage(metrics=metrics, header=header)
    event_by_address = {item.address.notepos: item for item in events}
    for source_line, lyric_lines in lyrics_by_music_line.items():
        source_events = _lyric_consumable_events(
            [item for item in events if item.event.span.start.line == source_line]
        )
        for verse, lyric_line in enumerate(lyric_lines, start=1):
            start = len(scratch.lyrics)
            _layout_lyric_line(
                scratch,
                lyric_line,
                0.0,
                verse,
                source_events,
                record_skips=True,
                source_voice_owner=(source_voice_owner_by_line or {}).get(source_line),
            )

            if gaps is not None:
                _record_lyric_gaps(lyric_line, scratch.lyrics[start:], event_by_address, gaps)

    uses_compact_latin_bilingual_profile = (
        metrics.note_start_x == 53.0
        and metrics.lyric_size == 16
        and any(len(lines) >= 2 for lines in lyrics_by_music_line.values())
        and all(
            unicodedata.east_asian_width(character) not in {"W", "F"}
            for lyric in scratch.lyrics
            for character in lyric.text
        )
    )
    result: dict[tuple[int, int], list[str]] = {}
    previous_key: tuple[int, int] | None = None
    for lyric in scratch.lyrics:
        if lyric.cipos is None or lyric.cipos not in event_by_address:
            if (
                append_floating_punctuation
                and previous_key is not None
                and lyric.text in {",", "，", "。", "！", "？", "、", "；", "："}
            ):
                result[previous_key][-1] += lyric.text
            continue
        event = event_by_address[lyric.cipos].event
        key = (event.span.start.line, event.index)
        if uses_compact_latin_bilingual_profile and lyric.profile_continuation:
            continue
        result.setdefault(key, []).append(lyric.text)
        previous_key = key
    if not uses_compact_latin_bilingual_profile:
        return {key: tuple(texts) for key, texts in result.items()}

    event_position_by_key = {
        (item.event.span.start.line, item.event.index): position
        for position, item in enumerate(events)
    }
    normalized: dict[tuple[int, int], tuple[str, ...]] = {}
    for key, texts in result.items():
        stripped = [text.rstrip(",.!?;:") for text in texts]
        position = event_position_by_key[key]
        next_is_extension = (
            position + 1 < len(events)
            and events[position + 1].event.kind == MusicTokenKind.EXTENSION
        )
        preserve_last_punctuation = (
            next_is_extension
            and len(texts) >= 2
            and texts[-1].endswith((",", ".", "!", "?", ";", ":"))
            and _compact_latin_clearance_units(stripped[-1])
            >= _compact_latin_clearance_units(stripped[0])
        )
        if preserve_last_punctuation:
            stripped[-1] = texts[-1]
        normalized[key] = tuple(
            _normalize_compact_latin_clearance_text(text, original=texts[index])
            for index, text in enumerate(stripped)
        )
    return normalized


def _compact_latin_clearance_units(text: str) -> int:
    return sum(1 if character.isascii() else 2 for character in text)


def _normalize_compact_latin_clearance_text(text: str, *, original: str) -> str:
    normalized = "".join(character if character.isascii() else "xx" for character in text)
    return normalized.ljust(3) if len(original) >= 3 and len(normalized) < 3 else normalized


def _record_lyric_gaps(
    line: LyricLineModel,
    lyrics: list[LayoutLyric],
    events: dict[str, LayoutEvent],
    gaps: dict[tuple[int, int], int],
) -> None:
    rendered = iter(lyrics)
    for i, token in enumerate(line.tokens):
        if token.kind != LyricTokenKind.TEXT:
            continue
        for lyric in rendered:
            if lyric.cipos is not None and lyric.cipos in events and token.raw in lyric.text:
                break
        else:
            return
        end = line.tokens[i + 1].span.start if i + 1 < len(line.tokens) else line.span.end
        gap = end.offset - token.span.end.offset
        if gap > 0:
            event = events[lyric.cipos].event
            key = (event.span.start.line, event.index)
            gaps[key] = max(gaps.get(key, 0), gap)


def _lyric_consumable_events(events: list[LayoutEvent]) -> list[LayoutEvent]:
    return [
        event
        for event in events
        if event.event.kind not in {MusicTokenKind.BARLINE, MusicTokenKind.EXTENSION}
    ]


def _single_voice_owner_by_line(system: SystemModel) -> dict[int, int]:
    if len(system.voices) != 1:
        return {}
    voice = system.voices[0]
    return {source_line: voice.voice for source_line in voice.music_line_numbers}


def _skip_bare_hidden_rests_for_lyric_line(
    events: list[LayoutEvent],
    event_index: int,
    lyric_line: LyricLineModel,
    source_voice_owner: int | None,
) -> int:
    keep_written = source_voice_owner is not None and lyric_line.voice == source_voice_owner
    while event_index < len(events):
        event = events[event_index].event
        if event.kind != MusicTokenKind.HIDDEN_REST or event.raw != "8":
            break
        if keep_written and event.index >= 0 and event.span.end.offset > event.span.start.offset:
            break
        event_index += 1
    return event_index


def _layout_lyric_line(
    layout: LayoutPage,
    lyric_line: LyricLineModel,
    y: float,
    verse: int,
    events: list[LayoutEvent],
    *,
    record_skips: bool = False,
    source_voice_owner: int | None = None,
) -> None:
    """Consume one token at a time and advance the music cursor only for occupied slots."""
    metrics = layout.metrics
    baseline = _verse_y(metrics, verse, y)
    tokens = lyric_line.tokens
    cursor = 0
    prefix = ""
    spans: list[SourceSpan] = []
    last: LayoutLyric | None = None
    attach = False
    annotations: list[LayoutLyric] = []

    def next_host(index: int) -> int:
        index = _skip_bare_hidden_rests_for_lyric_line(
            events, index, lyric_line, source_voice_owner
        )
        return _skip_implicit_hidden_placeholders(events, index)

    for i, token in enumerate(tokens):
        kind, raw = token.kind, token.raw
        previous = tokens[i - 1].kind if i else None
        joined = attach
        attach = kind == LyricTokenKind.EXTEND
        if kind in {LyricTokenKind.SKIP, LyricTokenKind.ANNOTATION}:
            cursor = _skip_implicit_hidden_placeholders(events, cursor)
            if kind == LyricTokenKind.SKIP:
                if record_skips and cursor < len(events):
                    layout.lyrics.append(_host_lyric(events[cursor], "", verse, y, metrics))
                cursor += 1
            elif cursor < len(events):
                last = _host_lyric(
                    events[cursor],
                    _annotation_text(raw),
                    verse,
                    baseline,
                    metrics,
                    (token.span,),
                    annotation=True,
                )
                annotations.append(last)
                layout.lyrics.append(last)
            continue
        if kind == LyricTokenKind.PUNCTUATION:
            opening = raw in {"(", "（"}
            aligned = previous in {LyricTokenKind.SEPARATOR, LyricTokenKind.SKIP} and cursor < len(
                events
            )
            if opening:
                # A pending join survives an opening parenthesis.
                attach = joined
                if _next_token_is_extend(tokens, i):
                    prefix += raw
                    spans.append(token.span)
                    continue
            elif aligned:
                if previous == LyricTokenKind.SKIP:
                    cursor = next_host(cursor)
                    if cursor >= len(events):
                        break
            elif last is not None and (previous == LyricTokenKind.EXTEND or raw == "'"):
                last.text += raw
                last.source_spans += (token.span,)
                continue
            elif raw not in {")", "）"} or cursor >= len(events):
                if last is not None:
                    last = LayoutLyric(
                        text=raw,
                        x=last.x + _floating_punctuation_x(last.text, raw, metrics),
                        y=last.y,
                        cipos=None,
                        verse=verse,
                        voice=last.voice,
                        line=last.line,
                        slot=last.slot,
                        source_spans=(token.span,),
                    )
                    layout.lyrics.append(last)
                continue
            if cursor < len(events):
                last = _host_lyric(events[cursor], raw, verse, baseline, metrics, (token.span,))
                layout.lyrics.append(last)
                cursor += 1
            continue
        if kind != LyricTokenKind.TEXT:
            continue
        text = " " + raw if _text_gets_leading_space(raw, previous) else raw
        if (
            last is not None
            and last.cipos is not None
            and (joined or _text_attaches_to_previous_ascii_lyric(raw, last, previous, tokens, i))
        ):
            if (
                not joined
                and last.text
                and not text.startswith(" ")
                and not last.text.endswith((" ", "'", "(", "（"))
            ):
                text = " " + text
            last.text += text
            last.source_spans += (token.span,)
            continue
        cursor = next_host(cursor)
        if cursor >= len(events):
            break
        last = _host_lyric(
            events[cursor],
            prefix + text,
            verse,
            baseline,
            metrics,
            (*spans, token.span),
            continuation=previous == LyricTokenKind.TEXT,
        )
        layout.lyrics.append(last)
        prefix = ""
        spans.clear()
        cursor += 1

    _append_empty_lyric_placeholders(layout, events[cursor:], verse, y)
    if tokens:
        _fixup_annotation_x(layout, events, verse, annotations)

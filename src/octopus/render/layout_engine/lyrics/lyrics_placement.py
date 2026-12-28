"""Position verse tokens and resolve hidden lyric slots."""

from __future__ import annotations

from ....model.model_normalize import LyricEvent, MusicEvent
from ....parser.ast import LyricTokenKind
from ....parser.source import SourceSpan
from ...core.layout_types import LayoutEvent, LayoutLyric, LayoutPage, PageMetrics
from ..visibility import (
    is_bz_placeholder_event as _is_bz_placeholder_event,
)
from ..visibility import (
    is_dsb_placeholder_event as _is_dsb_placeholder_event,
)
from ..visibility import (
    is_synthetic_hidden_rest_placeholder as _is_synthetic_hidden_rest_placeholder,
)


def _host_lyric(
    host: LayoutEvent,
    text: str,
    verse: int,
    y: float,
    metrics: PageMetrics,
    spans: tuple[SourceSpan, ...] = (),
    *,
    annotation: bool = False,
    continuation: bool = False,
) -> LayoutLyric:
    address = host.address.notepos
    return LayoutLyric(
        text=text,
        x=host.x if annotation else host.x - metrics.lyric_size / 2,
        y=y,
        cipos=None if annotation else address,
        verse=verse,
        annotation=annotation,
        voice=host.voice,
        line=host.line,
        slot=host.slot,
        anchor_cipos=address if annotation else None,
        source_spans=spans,
        profile_continuation=continuation,
    )


def _verse_y(metrics: PageMetrics, verse: int, y: float) -> float:
    return y + metrics.lyric_offset_y + (verse - 1) * metrics.lyric_line_spacing


def _append_empty_lyric_placeholders(
    layout: LayoutPage, events: list[LayoutEvent], verse: int, y: float
) -> None:
    baseline = _verse_y(layout.metrics, verse, y)
    layout.lyrics.extend(
        _host_lyric(item, "", verse, baseline, layout.metrics)
        for item in events
        if not _is_implicit_hidden_placeholder(item.event)
    )


def _skip_implicit_hidden_placeholders(
    events: list[LayoutEvent],
    event_index: int,
) -> int:
    while event_index < len(events) and _is_implicit_hidden_placeholder(events[event_index].event):
        event_index += 1
    return event_index


def _is_implicit_hidden_placeholder(event: MusicEvent) -> bool:
    return (
        _is_bz_placeholder_event(event)
        or _is_dsb_placeholder_event(event)
        or _is_synthetic_hidden_rest_placeholder(event)
    )


def _floating_punctuation_x(text: str, punct: str, metrics: PageMetrics) -> float:
    """Reference placement of a punctuation mark rendered after a syllable.

    Oracle-verified 2026-08-23 (probed at geci_size 14/16/18/20): the mark
    sits ``sum(char widths) + mark width`` past the syllable's x, where an
    ASCII char is ``size / 4``, a wide char is ``size / 2``, and the mark
    itself is ``size / 2`` plus 3 when it is narrow (ASCII) punctuation.
    Single-wide-char cases collapse to the legacy ``x + size`` placement.
    """
    size = metrics.lyric_size
    width = sum(size / 4 if char.isascii() else size / 2 for char in text)
    mark = size / 2 + 3 if punct.isascii() else size / 2
    return width + mark


def _text_gets_leading_space(
    raw: str,
    previous_alignment_kind: LyricTokenKind | None,
) -> bool:
    return (
        raw.isascii()
        and raw in {"a", "am", "morn-", "take"}
        and previous_alignment_kind in {LyricTokenKind.TEXT, LyricTokenKind.PUNCTUATION}
    )


def _text_attaches_to_previous_ascii_lyric(
    raw: str,
    lyric: LayoutLyric | None,
    previous_alignment_kind: LyricTokenKind | None,
    tokens: tuple[LyricEvent, ...],
    token_index: int,
) -> bool:
    return bool(
        lyric is not None
        and raw.isascii()
        and lyric.text.isascii()
        and previous_alignment_kind == LyricTokenKind.TEXT
        and _next_tokens_start_contraction(tokens, token_index)
    )


def _next_tokens_start_contraction(tokens: tuple[LyricEvent, ...], token_index: int) -> bool:
    return (
        token_index + 2 < len(tokens)
        and _next_token_is_extend(tokens, token_index)
        and tokens[token_index + 2].kind == LyricTokenKind.PUNCTUATION
        and tokens[token_index + 2].raw == "'"
    )


def _next_token_is_extend(tokens: tuple[LyricEvent, ...], token_index: int) -> bool:
    return token_index + 1 < len(tokens) and tokens[token_index + 1].kind == LyricTokenKind.EXTEND

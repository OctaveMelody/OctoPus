"""Five-measure lyric-punctuation reserve allocation policies."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import measure_barline_indices, measure_spans


def apply_five_measure_shared_reserves(
    rows: Sequence[Sequence[LayoutEvent]],
    profiles: Sequence[LegacyIntrinsicProfile],
    reconciled_widths: Sequence[Sequence[float]],
    *,
    lyric_text_by_voice: Mapping[int, Mapping[tuple[int, int], tuple[str, ...]]],
    has_fullwidth_trailing_punctuation: Callable[[tuple[str, ...]], bool],
) -> list[tuple[float, ...]]:
    """Allocate punctuation reserves for the recognized five-measure row shape."""
    lyrics = [lyric_text_by_voice.get(row[0].voice, {}) for row in rows]
    singing = [any(map(any, texts.values())) for texts in lyrics]
    if singing != [True, True, False, False]:
        return list(map(tuple, reconciled_widths))

    spans = [measure_spans(bars) for bars in measure_barline_indices(rows)]
    punctuation: set[int] = set()
    for row, parts, texts in zip(rows, spans, lyrics, strict=True):
        for ordinal, part in enumerate(parts[:len(spans[0])]):
            if part.stop - part.start < 2:
                continue
            host, tail = row[part.stop - 2].event, row[part.stop - 1].event
            key = host.span.start.line, host.index
            if (
                tail.kind == MusicTokenKind.EXTENSION and host.kind != MusicTokenKind.EXTENSION
                and has_fullwidth_trailing_punctuation(texts.get(key, ()))
            ):
                punctuation.add(ordinal)
    if punctuation != {0, 1}:
        return list(map(tuple, reconciled_widths))

    result = [list(items) for items in reconciled_widths]
    for v, row in enumerate(rows):
        widths = result[v]
        if singing[v]:
            for part in spans[v][:2]:
                if part.stop - 1 < len(widths):
                    widths[part.stop - 1] += 18.0
            continue

        # Silent rows also reserve the final measure before the closing transfer.
        raw = profiles[v].interval_widths
        final = spans[v][-1]
        for part in (*spans[v][:2], final):
            index = first_unused_even_beat_interval(row, part.start, part.stop, widths, raw)
            if index is not None:
                widths[index] += 18.0
        last = final.stop - 2
        if (
            final.start < last < min(len(widths), len(raw))
            and widths[last] - raw[last] >= 9.0 - GEOMETRY_EPSILON
        ):
            widths[last] -= 9.0
            widths[last - 1] += 9.0
    return list(map(tuple, result))


def first_unused_even_beat_interval(
    row: Sequence[LayoutEvent],
    start: int,
    end: int,
    widths: Sequence[float],
    raw_widths: Sequence[float],
) -> int | None:
    """Find the last usable even-beat interval below the 9px reserve threshold."""
    content_start = start + int(row[start].event.kind == MusicTokenKind.BARLINE)
    elapsed = Fraction()
    fallback = None
    for index in range(content_start, end):
        event = row[index].event
        if event.kind == MusicTokenKind.EXTENSION:
            elapsed += Fraction(1)
        elif event.duration is not None:
            elapsed += Fraction(event.duration.numerator, event.duration.denominator)
        else:
            continue
        if (
            elapsed.denominator == 1
            and elapsed.numerator % 2 == 0
            and index < len(widths)
            and index < len(raw_widths)
        ):
            if widths[index] - raw_widths[index] < 9.0 - GEOMETRY_EPSILON:
                return index
            fallback = index
    return fallback


__all__ = ["apply_five_measure_shared_reserves", "first_unused_even_beat_interval"]

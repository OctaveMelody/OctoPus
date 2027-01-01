"""Pure row rhythm, onset, and lyric-host signature policies."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from fractions import Fraction
from itertools import pairwise

from octopus.normalization.types import MusicEvent

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..signatures import event_signature, measure_durations

RowLyrics = tuple[tuple[str, ...], ...]


def ascii_lyrics(verses: Iterable[Sequence[str]]) -> bool:
    return all(c.isascii() or c.isspace() for texts in verses for text in texts for c in text)


def _ascii_dual_dsb(
    events: Iterable[LayoutEvent], verses: int,
    voices: Mapping[int, Mapping[tuple[int, int], tuple[str, ...]]],
) -> bool:
    return verses >= 2 and any("&dsb_a" in i.event.code for i in events) and all(
        ascii_lyrics(lyrics.values()) for lyrics in voices.values()
    )


def _spaced_slur(
    events: Iterable[MusicEvent], lyrics: Mapping[tuple[int, int], tuple[str, ...]],
) -> bool:
    return any(
        "(" in a.code and ")" in b.code and text.startswith("\u3000")
        for a, b in pairwise(events) for text in lyrics.get((a.span.start.line, a.index), ())
    )


_Lyrics = Mapping[tuple[int, int], Sequence[str]]


def row_lyric_hosts(row: Sequence[LayoutEvent], texts: _Lyrics) -> Iterable[Sequence[str]]:
    return (texts.get((i.event.span.start.line, i.event.index), ()) for i in row)


def row_lyric_profiles(row: Sequence[LayoutEvent], texts: _Lyrics) -> RowLyrics:
    """Keep source order and explicit empty syllables, ignoring off-row lyrics."""
    return tuple(map(tuple, row_lyric_hosts(row, texts)))


def lyricless_hook(row: Sequence[LayoutEvent], texts: _Lyrics) -> bool:
    hooked = bool(row) and "zkh" in row[0].event.decorations
    return hooked and not any(map(any, row_lyric_hosts(row, texts)))


def has_single_verse(profiles: Sequence[Sequence[str]]) -> bool:
    return any(any(p) for p in profiles) and all(len(p) <= 1 for p in profiles)


def row_event_onsets(row: Sequence[LayoutEvent]) -> tuple[Fraction, ...]:
    onset = Fraction()
    result: list[Fraction] = []
    for item in row:
        result.append(onset)
        if item.event.kind != MusicTokenKind.BARLINE:
            onset += event_duration_fraction(item.event)
    return tuple(result)


def shared_row_rhythm_signature(row: Sequence[LayoutEvent]) -> tuple[object, ...]:
    pitched = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE, MusicTokenKind.EXTENSION}
    return tuple(
        ("pitched-or-extension", *signature[1:]) if signature[0] in pitched else signature
        for signature in map(event_signature, row)
    )


def shared_measure_durations(
    rows: Sequence[Sequence[LayoutEvent]], *, ignore_dsb_placeholders: bool = False,
) -> tuple[Fraction, ...] | None:
    """An empty shared timeline is distinct from disagreement between voices."""
    totals = (measure_durations(r, ignore_dsb_placeholders=ignore_dsb_placeholders) for r in rows)
    first = next(totals, None)
    return first if all(other == first for other in totals) else None


def shared_measure_durations_match(
    rows: Sequence[Sequence[LayoutEvent]], *, ignore_dsb_placeholders: bool = False,
) -> bool:
    totals = shared_measure_durations(rows, ignore_dsb_placeholders=ignore_dsb_placeholders)
    return totals is not None


__all__ = [
    "row_event_onsets",
    "shared_measure_durations_match",
    "shared_row_rhythm_signature",
]

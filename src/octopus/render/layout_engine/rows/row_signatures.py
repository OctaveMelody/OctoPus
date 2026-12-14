"""Pure row rhythm, onset, and lyric-host signature policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..signatures import measure_durations


def row_lyric_profiles(
    row: Sequence[LayoutEvent],
    texts: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[Sequence[str], ...]:
    """Keep source order and explicit empty syllables, ignoring off-row lyrics."""
    return tuple(texts.get((i.event.span.start.line, i.event.index), ()) for i in row)


def has_single_verse(profiles: Sequence[Sequence[str]]) -> bool:
    return any(any(p) for p in profiles) and all(len(p) <= 1 for p in profiles)


def row_event_has_lyric(
    row: Sequence[LayoutEvent],
    index: int,
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> bool:
    item = row[index]
    return bool(lyric_text_by_event.get((item.event.span.start.line, item.event.index), ()))


def row_event_onsets(row: Sequence[LayoutEvent]) -> tuple[Fraction, ...]:
    onset = Fraction()
    result: list[Fraction] = []
    for item in row:
        result.append(onset)
        if item.event.kind != MusicTokenKind.BARLINE:
            onset += event_duration_fraction(item.event)
    return tuple(result)


def shared_row_rhythm_signature(row: Sequence[LayoutEvent]) -> tuple[object, ...]:
    return tuple(
        (
            (
                "pitched-or-extension"
                if item.event.kind
                in {
                    MusicTokenKind.NOTE,
                    MusicTokenKind.RHYTHM_NOTE,
                    MusicTokenKind.EXTENSION,
                }
                else item.event.kind
            ),
            event_duration_fraction(item.event),
            item.event.duration_dots,
            item.event.duration_slashes,
            item.event.code.count("("),
            item.event.code.count(")"),
        )
        for item in row
    )


def shared_measure_durations_match(
    rows: Sequence[Sequence[LayoutEvent]],
    *,
    ignore_dsb_placeholders: bool = False,
) -> bool:
    return (
        len(
            {
                measure_durations(row, ignore_dsb_placeholders=ignore_dsb_placeholders)
                for row in rows
            }
        )
        == 1
    )


__all__ = [
    "row_event_has_lyric",
    "row_event_onsets",
    "shared_measure_durations_match",
    "shared_row_rhythm_signature",
]

"""Cross-row hook ownership planning for voice-row justification."""

from __future__ import annotations

from dataclasses import dataclass

from ...parser.ast import MusicTokenKind
from ..core.layout_types import LayoutEvent


@dataclass(frozen=True)
class CrossRowHookPlan:
    lyricless_rows: frozenset[int]
    width_adjustments: dict[int, float]
    lyric_to_lyricless_adjustments: dict[int, float]
    lyric_to_lyricless_openers: frozenset[int]
    closes: tuple[bool, ...]


def plan_cross_row_hooks(
    rows: list[list[LayoutEvent]],
    lyric_text_by_event: dict[tuple[int, int], tuple[str, ...]],
) -> CrossRowHookPlan:
    lyricless_rows: set[int] = set()
    width_adjustments: dict[int, float] = {}
    lyric_to_lyricless_adjustments: dict[int, float] = {}
    lyric_to_lyricless_openers: set[int] = set()
    closes = tuple(any("ykh" in i.event.decorations for i in row) for row in rows)
    has_text = [
        any(any(lyric_text_by_event.get((i.event.span.start.line, i.event.index), ())) for i in row)
        for row in rows
    ]
    # Sweep backwards so each opener sees its nearest closing row.
    end: int | None = None
    for start in reversed(range(len(rows))):
        row = rows[start]
        if closes[start]:
            end = start
            continue
        if end is None or not any("zkh" in i.event.decorations for i in row):
            continue
        if has_text[start] or not any(has_text[start:end + 1]):
            lyricless_rows.update(i for i in range(start, end + 1) if not has_text[i])
        opener = row[0].event
        if (
            not has_text[start] and "zkh" in opener.decorations and not opener.duration_slashes
            and "(" in opener.code and opener.octave > 0
        ):
            width_adjustments[start] = 9.0
            width_adjustments[end] = -9.0
        elif has_text[start] and not has_text[end] and any(
            "ykh" in item.event.decorations
            and item.event.kind in {MusicTokenKind.EXTENSION, MusicTokenKind.HIDDEN_REST}
            for item in rows[end]
        ):
            lyric_to_lyricless_openers.add(start)
            lyric_to_lyricless_adjustments[end] = -9.0

    return CrossRowHookPlan(
        frozenset(lyricless_rows), width_adjustments, lyric_to_lyricless_adjustments,
        frozenset(lyric_to_lyricless_openers), closes,
    )

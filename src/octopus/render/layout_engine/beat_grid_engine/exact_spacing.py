"""Exact rational column, accidental, annotation, and terminal reserves."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

from octopus.normalization.types import MusicEvent
from octopus.render.layout_engine.beat_grid_engine.spacing import (
    is_note,
    leading_width,
    target_spacing,
    within_beat_trailing,
)
from octopus.render.layout_engine.beat_grid_engine.types import UNDERLINED_NOTE_STEP, _ExactGridItem


def _annotation_widths(event: MusicEvent) -> tuple[Fraction, Fraction]:
    """Key changes and slides stack outside the dot/overflow maximum."""
    marks = event.decorations or ()
    before = 25 * marks.count("zkh")
    after = before + 25 * marks.count("ykh") + 15 * (marks.count("shy") + marks.count("xhy"))
    return Fraction(before, 2), Fraction(after, 2)


# Only half-unit steps (5, 12.5, 25, 37.5) cross from natural to exact
# primitives. Keep lyric overflow, onsets and all combined steps rational.
def _column_lead(item: _ExactGridItem) -> Fraction:
    return Fraction(leading_width(item.event, True, None)) + _annotation_widths(item.event)[0]


def _within_beat_spacing_fraction(
    previous: _ExactGridItem, current: _ExactGridItem
) -> Fraction:
    """6/8 probes J-L: even a plain tied note takes the underlined base.

    The previous accidental reserves five at the terminal. Overflow only
    widens the step after clearing that reserve and the dot trail.
    """
    a, b = previous.event, current.event
    base = UNDERLINED_NOTE_STEP if previous.tied else max(target_spacing(a), target_spacing(b))
    accidental = 5 if is_note(a) and a.accidental is not None else 0
    return (
        Fraction(base)
        + Fraction(leading_width(b, False, a))
        + max(Fraction(within_beat_trailing(a)), previous.overflow - accidental)
        + _annotation_widths(a)[1]
        + _annotation_widths(b)[0]
    )


def _beat_trailing(rows: Sequence[Sequence[_ExactGridItem]], count: int) -> Fraction:
    """As-Wished-Choir p1: reserve once per accented union column.

    Short rows spend overflow on their first missing column. Only full
    rows can exceed the union reserve, using their own accidental counts.
    """
    accented: set[int] = set()
    trailing = Fraction()
    for items in rows:
        own = {
            i for i, item in enumerate(items)
            if is_note(item.event) and item.event.accidental is not None
        }
        accented.update(own)
        if len(items) == count:
            last = items[-1]
            trail = Fraction(within_beat_trailing(last.event)) + 5 * len(own)
            width = max(trail, last.overflow) + _annotation_widths(last.event)[1]
            trailing = max(trailing, width)
    return max(trailing, Fraction(5 * len(accented)))


def _phantom_column_step_fraction(
    rows: Sequence[Sequence[_ExactGridItem]], index: int, items: Sequence[_ExactGridItem]
) -> Fraction:
    """A short row adds its final lyric and marks to the occupied column's lead."""
    base = max(
        Fraction(target_spacing(row[index].event)) + _column_lead(row[index])
        for row in rows if index < len(row)
    )
    return base + items[-1].overflow + _annotation_widths(items[-1].event)[1]

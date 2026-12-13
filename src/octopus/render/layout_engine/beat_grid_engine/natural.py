"""Compute floating natural layouts, measure widths, and compression scales."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import pairwise, zip_longest

from octopus.normalization.types import MusicEvent
from octopus.render.layout_engine.beat_grid_engine.analysis import analyze_line_with_lyric_text
from octopus.render.layout_engine.beat_grid_engine.spacing import (
    beat_barline_trailing,
    beat_terminal,
    leading_width,
    within_beat_spacing,
)
from octopus.render.layout_engine.beat_grid_engine.types import (
    BARLINE_GAP,
    FINAL_SYMBOL_WIDTH,
    PLAIN_NOTE_STEP,
    UNDERLINED_NOTE_STEP,
    BeatGridLayout,
    Line,
)


def natural_layout(lines: Sequence[Line]) -> BeatGridLayout:
    """Natural (uncompressed) layout of a group of analyzed lines.

    ``lines[line]`` is the line's measures (from :func:`analyze_line`). Returns
    the barline x offsets, the per-line note x offsets, and the final barline x
    offset, all measured from the group start (offset 0).
    """
    bars: list[float] = []
    notes: list[list[float]] = [[] for _ in lines]
    origin = 0.0
    for measure in zip_longest(*lines, fillvalue=[]):
        start = bar = 0.0
        for rows in zip_longest(*measure, fillvalue=[]):
            active = [items for items in rows if items]
            count = max(map(len, active), default=0)
            columns = [
                max((leading_width(items[0][0], True, None) for items in active), default=0.0)
            ]
            for i in range(1, count):
                step = max(
                    within_beat_spacing(items[i - 1][0], items[i][0], items[i - 1][1])
                    for items in active
                    if i < len(items)
                )
                columns.append(columns[-1] + step)
            for offsets, items in zip(notes, rows, strict=True):
                offsets.extend(origin + start + column for column in columns[: len(items)])
            terminals = [beat_terminal([event for event, _ in items]) for items in active]
            base = columns[-1] + PLAIN_NOTE_STEP + max(terminals, default=0.0)
            # The longest lyric can belong to a shorter row.
            widths = [
                columns[len(items) - 1] + PLAIN_NOTE_STEP + tail + items[-1][1]
                for items, tail in zip(active, terminals, strict=True)
            ]
            bar = (
                start
                + columns[-1]
                + BARLINE_GAP
                + max(map(beat_barline_trailing, active), default=0.0)
            )
            start += max([base, *widths])
        bars.append(origin + bar)
        origin = bars[-1] + BARLINE_GAP
    return BeatGridLayout(tuple(bars), tuple(map(tuple, notes)), bars[-1] if bars else 0.0)


def natural_measure_widths(layout: BeatGridLayout) -> tuple[float, ...]:
    """Return the distance between consecutive barlines."""
    return tuple(end - start for start, end in pairwise((0.0, *layout.bar_x_offsets)))


def natural_measure_widths_for_lines(
    lines: Sequence[Sequence[MusicEvent]],
    lyric_text_by_line: Sequence[Mapping[tuple[int, int], Sequence[str]]],
) -> tuple[float, ...] | None:
    """Build natural shared-measure widths from normalized line associations.

    ``None`` means the lines do not expose one common measure topology.  The
    outer shared-system reconciler treats that as a near miss and leaves its
    existing family-specific policy in charge.
    """
    if len(lines) != len(lyric_text_by_line) or not lines:
        return None
    analyzed = [
        analyze_line_with_lyric_text(events, lyrics)
        for events, lyrics in zip(lines, lyric_text_by_line, strict=True)
    ]
    if not analyzed or len({len(line) for line in analyzed}) != 1:
        return None
    return natural_measure_widths(natural_layout(analyzed))


def compression_scale(available: float, natural_end_offset: float) -> float:
    """Scale that fits the natural layout into the available width.

    ``available`` is the usable width (right edge minus start). Mirrors the
    reference: ``scale = (available + 14) / (natural_end + 25)`` where 14 is
    ``FINAL_SYMBOL_WIDTH`` and 25 is ``UNDERLINED_NOTE_STEP``.
    """
    return (available + FINAL_SYMBOL_WIDTH) / (natural_end_offset + UNDERLINED_NOTE_STEP)

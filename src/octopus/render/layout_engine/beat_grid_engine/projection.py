"""Project exact shared columns into geometry keyed by source event identity."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction
from itertools import zip_longest
from types import MappingProxyType

from octopus.parser.ast import MusicTokenKind
from octopus.render.layout_engine.beat_grid_engine.analysis import (
    _analyze_line_exact,
    _repartition_exact_lines,
)
from octopus.render.layout_engine.beat_grid_engine.exact_spacing import (
    _accidental_column_reserve,
    _annotation_widths,
    _barline_trailing_for_beat,
    _leading_width_fraction,
    _phantom_column_step_fraction,
    _within_beat_spacing_fraction,
)
from octopus.render.layout_engine.beat_grid_engine.grace import _grace_marker_shifts
from octopus.render.layout_engine.beat_grid_engine.meter import _apply_meter_label_shifts
from octopus.render.layout_engine.beat_grid_engine.types import (
    BARLINE_GAP,
    PLAIN_NOTE_STEP,
    BeatShape,
    GridEventKey,
    SharedGridProjection,
    SharedGridRow,
)


def project_shared_grid(
    rows: Sequence[SharedGridRow],
    *,
    majority_beat_shape: BeatShape | None = None,
) -> SharedGridProjection:
    """Project rows onto one event-keyed natural beat grid.

    The projection is a direct union of event columns.  Every note-like event
    gets an offset by :class:`GridEventKey`; no later lookup by row position or
    sorted x-coordinate is required.  Rows with different event densities,
    hidden rests, sustain events, or lyric widths therefore contribute their
    own columns to the same measure/beat union.
    """
    exact_lines = [_analyze_line_exact(row.events, row.lyric_text_by_event) for row in rows]
    if majority_beat_shape is not None:
        exact_lines = _repartition_exact_lines(exact_lines, majority_beat_shape)
    # An opening |/ skips its gap unless it carries an inline meter label.
    leading = all(line and not line[0] for line in exact_lines)

    def zero_gap(row: SharedGridRow) -> bool:
        code = next((e.code or "" for e in row.events if e.kind == MusicTokenKind.BARLINE), "")
        return code.startswith("|n") and "'p:" not in code

    zero_gap_leading = bool(rows) and leading and all(map(zero_gap, rows))
    event_x_offsets: dict[GridEventKey, Fraction] = {}
    event_onsets: dict[GridEventKey, Fraction] = {}
    lyric_overflows: dict[GridEventKey, Fraction] = {}
    event_positions: dict[GridEventKey, tuple[int, int, int]] = {}
    barline_x_offsets: list[Fraction] = []
    measure_ranges: list[tuple[Fraction, Fraction]] = []
    measure_widths: list[Fraction] = []
    measure_start = Fraction(0, 1)

    for measure_index, measure in enumerate(zip_longest(*exact_lines, fillvalue=[])):
        start = bar_relative = Fraction()
        for beat_index, beat in enumerate(zip_longest(*measure, fillvalue=[])):
            active = [items for items in beat if items]
            count = max(map(len, active), default=0)
            columns = [
                max(
                    (
                        _leading_width_fraction(items[0].event, True, None)
                        + _annotation_widths(items[0].event)[0]
                        for items in active
                    ),
                    default=Fraction(),
                )
            ]
            for i in range(1, count):
                # A shorter row spends its lyric overflow on the first missing column.
                steps = (
                    _within_beat_spacing_fraction(items[i - 1], items[i])
                    if i < len(items)
                    else _phantom_column_step_fraction(active, i, items)
                    for items in active
                    if i <= len(items)
                )
                columns.append(columns[-1] + max(steps))
            for row, items in zip(rows, beat, strict=True):
                for i, item in enumerate(items):
                    key = GridEventKey.for_event(item.event, row.voice_index)
                    event_x_offsets[key] = measure_start + start + columns[i]
                    event_onsets[key] = item.onset
                    lyric_overflows[key] = item.overflow
                    event_positions[key] = (measure_index, beat_index, i)

            # The final column is rightmost. Its maximum reserve already covers
            # each shorter row, including accidentals in distinct union columns.
            trailing = _accidental_column_reserve(active)
            for items in active:
                own = _accidental_column_reserve([items])
                trailing = max(
                    trailing, _barline_trailing_for_beat(items, len(items) == count, own)
                )
            bar_relative = start + columns[-1] + Fraction(BARLINE_GAP) + trailing
            start += columns[-1] + Fraction(PLAIN_NOTE_STEP) + trailing
        barline_x = measure_start + bar_relative
        barline_x_offsets.append(barline_x)
        measure_ranges.append((measure_start, barline_x))
        measure_widths.append(bar_relative)
        measure_start = barline_x
        if any(measure) or not zero_gap_leading:
            measure_start += Fraction(BARLINE_GAP)

    _apply_meter_label_shifts(rows, event_x_offsets, barline_x_offsets)
    natural_width = barline_x_offsets[-1] if barline_x_offsets else Fraction()
    # Leading bars reduce only the compression width, never event positions.
    if leading:
        natural_width -= Fraction(5) if zero_gap_leading else Fraction(5, 2)
    grace_shifts = _grace_marker_shifts(
        rows,
        exact_lines,
        event_positions,
        event_x_offsets,
        event_onsets,
        barline_x_offsets,
    )
    return SharedGridProjection(
        event_x_offsets=MappingProxyType(event_x_offsets),
        event_onsets=MappingProxyType(event_onsets),
        lyric_overflows=MappingProxyType(lyric_overflows),
        barline_x_offsets=tuple(barline_x_offsets),
        measure_ranges=tuple(measure_ranges),
        measure_widths=tuple(measure_widths),
        natural_width=natural_width,
        event_grace_shifts=MappingProxyType(grace_shifts[0]),
        barline_grace_shifts=grace_shifts[1],
        grace_reservation_total=grace_shifts[2],
        grace_left_delta=grace_shifts[3],
    )


# More explicit spelling for callers that want to make the event-keyed nature
# of the operation visible at the call site.
project_event_keyed_grid = project_shared_grid

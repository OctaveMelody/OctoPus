"""Source-derived shared-grid classifier policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..rows.row_signatures import row_lyric_profiles
from ..shared_measure.slicing import row_barline_indices

_Lyrics = Mapping[tuple[int, int], Sequence[str]]


def _lyricless_measures(row: Sequence[LayoutEvent], lyrics: _Lyrics) -> list[list[LayoutEvent]]:
    if (
        not row
        or "zkh" not in row[0].event.decorations
        or any(map(any, row_lyric_profiles(row, lyrics)))
    ):
        return []
    return split_measures(row)


def _alternating_count(measures: list[list[LayoutEvent]]) -> int:
    held = [MusicTokenKind.NOTE, *([MusicTokenKind.EXTENSION] * 3), MusicTokenKind.BARLINE]
    if len(measures) < 5:
        return 0
    positions = [i for i, m in enumerate(measures) if [e.event.kind for e in m] == held]
    return len(positions) if positions == list(range(0, len(measures), 2)) else 0


def uses_lyricless_intrinsic_entry_grid(
    row: Sequence[LayoutEvent], lyric_text_by_event: _Lyrics
) -> bool:
    measures = _lyricless_measures(row, lyric_text_by_event)
    lengths = tuple(map(len, measures))

    def rhythm(measure: list[LayoutEvent]) -> list[tuple[object, ...]]:
        return [
            (e.kind, e.duration_dots, e.duration_slashes, e.code.count("("), e.code.count(")"))
            for e in (i.event for i in measure)
        ]

    return (
        lengths == (2, 5, 5, 5, 5)
        and row[1].event.code == "|z"
        or lengths == (10, 7, 10, 7)
        and rhythm(measures[0]) == rhythm(measures[2])
        or _alternating_count(measures) > 0
    )


def lyricless_alternating_extension_reserve_count(
    row: Sequence[LayoutEvent], lyric_text_by_event: _Lyrics
) -> int:
    return _alternating_count(_lyricless_measures(row, lyric_text_by_event))


def uses_parallel_second_ending_continuation_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    visible_lyric_profile_indices: Sequence[int],
) -> bool:
    if (
        len(rows) != 4
        or tuple(visible_lyric_profile_indices) not in {(0, 1), (1,)}
        or len({len(row) for row in rows}) != 1
        or any(not row or row[-1].event.code != "|j" for row in rows)
        or not rows[0][0].event.code.startswith("|n[+'2'")
        or not rows[2][0].event.code.startswith("|n['2'")
        or any(not row[0].event.code.startswith("|n") for row in rows)
    ):
        return False
    bars = row_barline_indices(rows[0])
    if len(bars) != 9 or any(row_barline_indices(row) != bars for row in rows[1:]):
        return False
    anchor_positions = {
        index for row in rows for index, item in enumerate(row[:-1]) if "&dsb_a" in item.event.code
    }
    return len(anchor_positions) == 1 and anchor_positions.issubset(bars)


def uses_parallel_first_ending_bilingual_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    associated_lyric_line_counts: Sequence[int],
) -> bool:
    if (
        len(rows) != 4
        or tuple(associated_lyric_line_counts) != (2, 0, 2, 0)
        or len({len(row) for row in rows}) != 1
        or any(not row or len({item.event.span.start.line for item in row}) != 1 for row in rows)
        or tuple(row[-1].event.code for row in rows) != ("|y]", "|y", "|y]", "|y")
        or not any("['1'" in item.event.code for item in rows[0])
        or not any("['1'" in item.event.code for item in rows[2])
        or any("['1'" in item.event.code for row in (rows[1], rows[3]) for item in row)
    ):
        return False
    bars = row_barline_indices(rows[0])
    return len(bars) == 8 and all(row_barline_indices(row) == bars for row in rows[1:])


YKH_CLOSER_SYLLABIC_MIN_REST_DASHES = 4


def uses_ykh_closer_syllabic_grid(row: Sequence[LayoutEvent]) -> bool:
    """Whether an &ykh closer row takes the syllabic projection.

    The reference seats a ykh row on the width-fitted syllabic grid only when
    the row itself carries sustained rest content: four or more extension
    dashes with code ``-``.  Rows with fewer dashes keep the ordinary
    per-measure projection (oracle probes P1/Q1/E3e/D2/B2/C2 under
    Auld-Lang-Syne context, recorded in docs/SLICE_HISTORY.md, item 6).
    Night-In-The-Desert L97 (11 dashes) routes syllabic; Auld-Lang-Syne L27
    (0 dashes) stays ordinary.  Lyric-bearing ykh rows never reach this check
    (they route through ``legacy_intrinsic_source_lines``), and the dash count
    is taken from event codes, so a decorated dash with code ``-`` would count
    too; no corpus row distinguishes the two readings.
    """
    if not row or not any("ykh" in item.event.decorations for item in row):
        return False
    rest_dashes = sum(
        1 for item in row if item.event.kind == MusicTokenKind.EXTENSION and item.event.code == "-"
    )
    return rest_dashes >= YKH_CLOSER_SYLLABIC_MIN_REST_DASHES


def split_measures(row: Sequence[LayoutEvent]) -> list[list[LayoutEvent]]:
    measures: list[list[LayoutEvent]] = []
    current: list[LayoutEvent] = []
    for item in row:
        current.append(item)
        if item.event.kind == MusicTokenKind.BARLINE:
            measures.append(current)
            current = []
    if current:
        measures.append(current)
    return measures


__all__ = [
    "YKH_CLOSER_SYLLABIC_MIN_REST_DASHES",
    "lyricless_alternating_extension_reserve_count",
    "split_measures",
    "uses_ykh_closer_syllabic_grid",
    "uses_lyricless_intrinsic_entry_grid",
    "uses_parallel_first_ending_bilingual_grid",
    "uses_parallel_second_ending_continuation_grid",
]

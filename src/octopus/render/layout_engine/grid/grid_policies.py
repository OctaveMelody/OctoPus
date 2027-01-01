"""Source-derived shared-grid classifier policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..rows.row_signatures import lyricless_hook
from ..shared_measure.slicing import row_barline_indices
from ..signatures import event_signature, measure_durations
from ..streams import split_events_into_measures as split_measures

_Lyrics = Mapping[tuple[int, int], Sequence[str]]


def _lyricless_measures(row: Sequence[LayoutEvent], lyrics: _Lyrics) -> list[list[LayoutEvent]]:
    return split_measures(row) if lyricless_hook(row, lyrics) else []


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
    if _alternating_count(measures):
        return True
    if len(measures) < 3 or measures[-1][-1].event.kind != MusicTokenKind.BARLINE:
        return False
    if any(i.block or "'p:" in i.event.code or i.event.kind == MusicTokenKind.HIDDEN_REST
           for i in row):
        return False
    lengths = list(map(len, measures))
    beats = measure_durations(row)
    if lengths[0] == 2 and measures[0][-1].event.code == "|z":
        return beats[0] == 1 and set(beats[1:]) == {4} and len(set(lengths[1:])) == 1
    # A dense opening repeats over two equally sized, less divided answers.
    return (
        len(measures) == 4 and lengths[0] > lengths[1] == lengths[3] and set(beats) == {4}
        and list(map(event_signature, measures[0])) == list(map(event_signature, measures[2]))
    )


def lyricless_alternating_extension_reserve_count(
    row: Sequence[LayoutEvent], lyric_text_by_event: _Lyrics
) -> int:
    return _alternating_count(_lyricless_measures(row, lyric_text_by_event))


def aligned_bars(rows: Sequence[Sequence[LayoutEvent]]) -> list[int]:
    """Return shared bar columns only when the entire slot grid agrees."""
    bars = row_barline_indices(rows[0]) if rows else []
    return bars if all(
        len(row) == len(rows[0]) and row_barline_indices(row) == bars for row in rows[1:]
    ) else []


def second_ending_boundary(
    rows: Sequence[Sequence[LayoutEvent]], visible_lyric_profile_indices: Sequence[int],
) -> int | None:
    """The continuation reserve belongs to the unique shared DSB anchor."""
    if (
        len(rows) != 4 or tuple(visible_lyric_profile_indices) not in {(0, 1), (1,)}
        or any(not row or row[-1].event.code != "|j" for row in rows)
        or not rows[0][0].event.code.startswith("|n[+'2'")
        or not rows[2][0].event.code.startswith("|n['2'")
        or any(not row[0].event.code.startswith("|n") for row in rows)
        or len(bars := aligned_bars(rows)) != 9
    ):
        return None
    anchors = {i for row in rows for i, item in enumerate(row[:-1]) if "&dsb_a" in item.event.code}
    return anchors.pop() if len(anchors) == 1 and anchors.issubset(bars) else None


def uses_parallel_first_ending_bilingual_grid(
    rows: Sequence[Sequence[LayoutEvent]], associated_lyric_line_counts: Sequence[int],
) -> bool:
    if len(rows) != 4 or tuple(associated_lyric_line_counts) != (2, 0, 2, 0):
        return False
    return len(aligned_bars(rows)) == 8 and all(
        len({item.event.span.start.line for item in row}) == 1
        and row[-1].event.code == ("|y]" if verses else "|y")
        and any("['1'" in item.event.code for item in row) == bool(verses)
        for row, verses in zip(rows, associated_lyric_line_counts, strict=True)
    )


__all__ = [
    "lyricless_alternating_extension_reserve_count",
    "split_measures",
    "uses_lyricless_intrinsic_entry_grid",
    "uses_parallel_first_ending_bilingual_grid",
    "aligned_bars",
    "second_ending_boundary",
]

"""Semantic reserve ownership for hidden-rest dotted rows."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..keys import SourceEventKey, source_event_key
from ..shared_measure.slicing import row_barline_indices
from .dotted_reserves import single_source_line, tie_role_ids

_SOUNDED = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}


def hidden_sentinel_dotted_terminal_reserve_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[SourceEventKey, SourceEventKey, SourceEventKey] | None:
    """Find lyric owners around a hidden-rest tie and final-measure dotted tie.

    Selection uses only the local construct topology and lyric ownership. Pitch,
    literal code, row length, event positions, and source identity do not select it.
    """
    if (
        len(row) < 4
        or row[-1].event.kind != MusicTokenKind.BARLINE
        or not single_source_line(row)
    ):
        return None

    sentinels = [
        index for index, item in enumerate(row)
        if item.event.kind == MusicTokenKind.HIDDEN_REST
    ]
    bars = row_barline_indices(row)
    if len(sentinels) != 1 or len(bars) < 2:
        return None

    def has_lyric(item: LayoutEvent) -> bool:
        return bool(
            lyric_text_by_event.get(
                (item.event.span.start.line, item.event.index),
                (),
            )
        )

    sentinel = sentinels[0]
    release_index, transfer_index = sentinel + 1, sentinel + 2
    if transfer_index >= len(row):
        return None
    release, transfer = row[release_index], row[transfer_index]
    tie_ids = tie_role_ids(transfer, "start")
    if (
        release.event.kind not in _SOUNDED
        or transfer.event.kind not in _SOUNDED
        or not tie_ids
        or not has_lyric(release)
        or not has_lyric(transfer)
        or not any(
            tie_ids & tie_role_ids(item, "end") for item in row[transfer_index + 1 :]
        )
    ):
        return None

    last_measure_start = bars[-2] + 1
    dotted_ties = [
        index
        for index in range(last_measure_start, bars[-1])
        if row[index].event.duration_dots > 0
        and tie_role_ids(row[index], "start")
        and has_lyric(row[index])
        and any(
            tie_role_ids(row[index], "start") & tie_role_ids(later, "end")
            for later in row[index + 1 : bars[-1]]
        )
    ]
    if len(dotted_ties) != 1:
        return None

    return (
        source_event_key(release), source_event_key(transfer), source_event_key(row[dotted_ties[0]])
    )


__all__ = ["hidden_sentinel_dotted_terminal_reserve_indices"]

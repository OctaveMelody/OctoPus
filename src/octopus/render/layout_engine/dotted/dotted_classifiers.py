"""Semantic reserve ownership for hidden-rest dotted rows."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..keys import SourceEventKey, source_event_key
from ..rows.row_signatures import row_lyric_profiles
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
    bars = row_barline_indices(row)
    if len(bars) < 2 or bars[-1] != len(row) - 1 or not single_source_line(row):
        return None
    sentinels = [i for i, item in enumerate(row) if item.event.kind == MusicTokenKind.HIDDEN_REST]
    if len(sentinels) != 1 or sentinels[0] + 2 >= len(row):
        return None
    lyrics = row_lyric_profiles(row, lyric_text_by_event)

    def sung_tie(index: int, stop: int) -> bool:
        starts = tie_role_ids(row[index], "start")
        return bool(lyrics[index] and starts) and any(
            starts & tie_role_ids(item, "end") for item in row[index + 1:stop]
        )

    first = sentinels[0] + 1
    release, transfer = row[first:first + 2]
    if release.event.kind not in _SOUNDED or transfer.event.kind not in _SOUNDED:
        return None
    if not lyrics[first] or not sung_tie(first + 1, len(row)):
        return None
    dotted_ties = [
        i for i in range(bars[-2] + 1, bars[-1])
        if row[i].event.duration_dots > 0 and sung_tie(i, bars[-1])
    ]
    if len(dotted_ties) != 1:
        return None

    return (
        source_event_key(release), source_event_key(transfer), source_event_key(row[dotted_ties[0]])
    )


__all__ = ["hidden_sentinel_dotted_terminal_reserve_indices"]

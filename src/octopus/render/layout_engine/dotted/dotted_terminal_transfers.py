"""Typed dotted-row policies that exchange interval and terminal ownership."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ...core.layout_types import LayoutEvent
from ..keys import SourceEventKey, source_event_key
from ..rows.row_signatures import row_lyric_profiles
from .dotted_reserves import beat_dots, has_tie_role


def lyricless_dotted_terminal_transfer(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[SourceEventKey, SourceEventKey] | None:
    """Transfer to two beat-ending dots under a lyricless opening hook."""
    if not row or "zkh" not in row[0].event.decorations or row[-1].event.code != "|":
        return None
    if any(map(any, row_lyric_profiles(row, lyric_text_by_event))):
        return None
    owners = beat_dots(row)
    if len(owners) != 2 or not has_tie_role(row[owners[1]], "start"):
        return None
    return source_event_key(row[owners[0]]), source_event_key(row[owners[1]])


def dotted_lyric_terminal_release_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[int, ...]:
    """A tied terminal subdivision funds the space for sung beat endings."""
    if len(row) < 2 or row[-1].event.code != "|" or not has_tie_role(row[-2], "end"):
        return ()
    lyrics = row_lyric_profiles(row, lyric_text_by_event)
    if max(map(len, lyrics), default=0) != 1:
        return ()
    owners = beat_dots(row)
    return owners if len(owners) == 4 and all(any(lyrics[i]) for i in owners) else ()


__all__ = [
    "dotted_lyric_terminal_release_indices",
    "lyricless_dotted_terminal_transfer",
]

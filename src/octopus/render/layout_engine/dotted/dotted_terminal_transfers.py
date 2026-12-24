"""Typed dotted-row policies that exchange interval and terminal ownership."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ...core.layout_types import LayoutEvent
from ..keys import SourceEventKey, source_event_key
from ..rows.row_signatures import row_lyric_profiles
from ..signatures import (
    construct_role_signature,
)
from .dotted_reserves import _at_dotted_onsets, _dotted_eighths, _first_event, _three_bars


def lyricless_dotted_terminal_transfer(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[SourceEventKey, SourceEventKey] | None:
    """Classify the three-measure lyricless row with two internal dotted owners."""

    if not row or not _three_bars(row, (10, 24, 39)):
        return None
    if "zkh" not in _first_event(row).event.decorations:
        return None

    if any(map(any, row_lyric_profiles(row, lyric_text_by_event))):
        return None

    dotted_positions = _dotted_eighths(row)
    if dotted_positions != (8, 19, 33):
        return None

    pairs = (3, 6, 14, 17, 19, 28, 34)
    roles = [(i, construct_role_signature(e)) for i, e in enumerate(row) if e.event.construct_roles]
    expected = [
        (i + offset, (role,)) for i in pairs for offset, role in enumerate(("tie:start", "tie:end"))
    ]
    if roles != expected:
        return None

    first, second, _ = dotted_positions
    return source_event_key(row[first]), source_event_key(row[second])


def dotted_lyric_terminal_release_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[int, ...]:
    """Return dotted lyric intervals paired with reduced terminal ownership."""

    if not row or not _three_bars(row, (10, 17, 27)):
        return ()

    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if max(map(len, lyric_profiles), default=0) != 1:
        return ()

    owners = _dotted_eighths(row)
    if not _at_dotted_onsets(row, owners, (0, 2, 4, 8)):
        return ()
    return owners if all(any(lyric_profiles[i]) for i in owners) else ()


__all__ = [
    "dotted_lyric_terminal_release_indices",
    "lyricless_dotted_terminal_transfer",
]

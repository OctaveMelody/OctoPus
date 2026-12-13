"""Typed dotted-row policies that exchange interval and terminal ownership."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..keys import SourceEventKey, source_event_key
from ..rows.row_signatures import row_lyric_profiles
from ..signatures import (
    construct_role_signature,
    event_signature,
)
from .dotted_reserves import _dotted_eighths, _three_bars


@dataclass(frozen=True, slots=True)
class LyriclessDottedTerminalTransfer:
    """Stable interval owners and conserved terminal release for one row."""

    reserve_event_keys: tuple[SourceEventKey, SourceEventKey]
    reserve_width: float = 9.0
    terminal_release: float = 18.0

    def __post_init__(self) -> None:
        if len(set(self.reserve_event_keys)) != 2:
            raise ValueError("dotted terminal reserve keys must be unique")
        if self.reserve_width <= 0 or self.terminal_release <= 0:
            raise ValueError("dotted terminal transfer widths must be positive")
        if self.terminal_release != len(self.reserve_event_keys) * self.reserve_width:
            raise ValueError("dotted terminal transfer must conserve total width")


def lyricless_dotted_terminal_transfer(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> LyriclessDottedTerminalTransfer | None:
    """Classify the three-measure lyricless row with two internal dotted owners."""

    if (
        len(row) != 40
        or not _three_bars(row, (10, 24, 39))
        or "zkh" not in row[0].event.decorations
    ):
        return None

    if any(map(any, row_lyric_profiles(row, lyric_text_by_event))):
        return None

    dotted_positions = _dotted_eighths(row)
    if dotted_positions != (8, 19, 33):
        return None

    pairs = (3, 6, 14, 17, 19, 28, 34)
    roles = [(i, construct_role_signature(e)) for i, e in enumerate(row) if e.event.construct_roles]
    expected = [
        (i + offset, (role,))
        for i in pairs
        for offset, role in enumerate(("tie:start", "tie:end"))
    ]
    if roles != expected:
        return None

    return LyriclessDottedTerminalTransfer(
        reserve_event_keys=(
            source_event_key(row[dotted_positions[0]]),
            source_event_key(row[dotted_positions[1]]),
        )
    )


def dotted_lyric_terminal_release_indices(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> tuple[int, ...]:
    """Return dotted lyric intervals paired with reduced terminal ownership."""

    if len(row) != 28 or not _three_bars(row, (10, 17, 27)):
        return ()

    lyric_profiles = row_lyric_profiles(row, lyric_text_by_event)
    if max(map(len, lyric_profiles), default=0) != 1:
        return ()

    note = MusicTokenKind.NOTE
    barline = MusicTokenKind.BARLINE
    expected_signature = (
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(3, 4), 1, 1, 1, 0),
        (note, Fraction(1, 2), 0, 1, 0, 1),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(3, 4), 1, 1, 0, 0),
        (note, Fraction(1, 3), 0, 1, 1, 0),
        (note, Fraction(1, 3), 0, 1, 0, 0),
        (note, Fraction(1, 3), 0, 1, 0, 1),
        (barline, Fraction(), 0, 0, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(3, 4), 1, 1, 1, 0),
        (note, Fraction(1), 0, 0, 0, 1),
        (MusicTokenKind.EXTENSION, Fraction(1), 0, 0, 0, 0),
        (MusicTokenKind.REST, Fraction(1, 2), 0, 1, 0, 0),
        (note, Fraction(1, 2), 0, 1, 0, 0),
        (barline, Fraction(), 0, 0, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(3, 4), 1, 1, 1, 0),
        (note, Fraction(1, 2), 0, 1, 0, 1),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 2), 0, 1, 0, 0),
        (note, Fraction(1, 4), 0, 2, 0, 0),
        (note, Fraction(1, 4), 0, 2, 1, 0),
        (note, Fraction(1), 0, 0, 0, 1),
        (barline, Fraction(), 0, 0, 0, 0),
    )
    if tuple(event_signature(item) for item in row) != expected_signature:
        return ()

    owners = (1, 6, 12, 19)
    return owners if all(any(lyric_profiles[i]) for i in owners) else ()


__all__ = [
    "LyriclessDottedTerminalTransfer",
    "dotted_lyric_terminal_release_indices",
    "lyricless_dotted_terminal_transfer",
]

"""Duration-slash group discovery for row and intrinsic layout policies."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

from ...parser.ast import MusicTokenKind
from ..core.layout_types import LayoutEvent
from ..core.source_timing import duration_marker_in_event


def duration_group_positions(
    row: Sequence[LayoutEvent],
    *,
    beat_duration: Fraction = Fraction(1, 1),
) -> tuple[frozenset[int], frozenset[int]]:
    """Return duration-group members and terminal positions in source order.

    Groups close at each beat boundary.  In compound eighth-note meters the
    beat is a dotted quarter note (three eighths), so slashed runs group per
    compound beat instead of per whole-note unit; this matches the reference
    width pattern where the last slashed event of each beat keeps the full
    step and the others inside the beat share the short step.
    """
    members: set[int] = set()
    terminals: set[int] = set()
    pending: int | None = None
    progress = Fraction()
    for index, item in enumerate(row):
        event = item.event
        if event.kind == MusicTokenKind.BARLINE:
            if pending is not None:
                terminals.add(pending)
            pending = None
            progress = Fraction()
            continue
        if event.kind == MusicTokenKind.EXTENSION or event.duration is None:
            continue
        if event.duration_slashes:
            members.add(index)
            pending = index
        progress += Fraction(event.duration.numerator, event.duration.denominator)
        if progress < beat_duration:
            continue
        progress %= beat_duration
        if pending is not None and not duration_marker_in_event(event, "~"):
            if beat_duration <= 1 or not _suppresses_beat_terminal(row, pending):
                terminals.add(pending)
            pending = None
    if pending is not None:
        terminals.add(pending)
    return frozenset(members), frozenset(terminals)


def _suppresses_beat_terminal(row: Sequence[LayoutEvent], index: int) -> bool:
    """A tie from a long note suppresses the bump only if short notes continue."""
    if index == 0 or index + 1 >= len(row):
        return False
    previous = row[index - 1].event
    following = row[index + 1].event
    return (
        following.kind == MusicTokenKind.NOTE and following.duration_slashes > 0
        and previous.duration_slashes == 0 and duration_marker_in_event(previous, "~")
    )


__all__ = ["duration_group_positions"]

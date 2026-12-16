"""Final alignment for parallel sustained rows with hidden sentinels."""

from __future__ import annotations

from collections import defaultdict

from ...parser.ast import MusicTokenKind
from ..core.layout_types import LayoutEvent


def align_parallel_sustain_sentinel_rows(events: list[LayoutEvent]) -> None:
    """Project hidden-sentinel variants onto their unique extension authority."""

    rows_by_line: dict[int, list[LayoutEvent]] = defaultdict(list)
    for item in events:
        rows_by_line[item.line].append(item)
    rows = list(rows_by_line.values())
    if len(rows) != 4 or len({len(r) for r in rows}) != 1 or any(
        r[-1].event.code != "|j" for r in rows
    ):
        return
    # One differing column of one sustain and three sentinels also proves bar alignment.
    kinds = [tuple(item.event.kind for item in col) for col in zip(*rows, strict=True)]
    differences = [col for col in kinds if len(set(col)) > 1]
    if len(differences) != 1:
        return
    column = differences[0]
    if column.count(MusicTokenKind.EXTENSION) != 1 or column.count(MusicTokenKind.HIDDEN_REST) != 3:
        return
    authority = rows[column.index(MusicTokenKind.EXTENSION)]
    for row in rows:
        for item, owner in zip(row, authority, strict=True):
            item.x = owner.x


__all__ = ["align_parallel_sustain_sentinel_rows"]

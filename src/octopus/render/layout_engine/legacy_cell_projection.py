"""Compress compatible ordinary rows using shared cell widths and grace reserves.

A mark is shared by matching measure signatures. A tied mark returns its
reserve after the tie. The final barline absorbs any remaining space.
"""

from __future__ import annotations

from itertools import pairwise

from ...model.model_normalize import MusicEvent
from ...parser.ast import MusicTokenKind
from ..core.layout_types import LayoutEvent
from .beat_grid_engine.natural import compression_scale
from .shared_measure.slicing import row_barline_indices

_BARLINE = "barline"
_HIDDEN = "hidden"
_REST = "rest"
_TIED_REST = "tied-rest"
_TIED = "tied"
_DOTTED = "dotted"
_QUARTER = "quarter"
_EIGHTH = "eighth"

# Natural cell weight of the gap that follows an event, by class pair.
_ATTACKS = (_DOTTED, _TIED, _QUARTER, _EIGHTH)
_BEAT_STARTS = (*_ATTACKS, _REST, _TIED_REST)
_CELL_WEIGHTS: dict[tuple[str, str], float] = {
    **{(_DOTTED, following): 50.0 for following in _BEAT_STARTS},
    (_DOTTED, _BARLINE): 47.5,
    **{(_BARLINE, following): 35.0 for following in _BEAT_STARTS},
    **{(_TIED, following): 25.0 for following in _ATTACKS},
    (_EIGHTH, _BARLINE): 35.0,
    (_EIGHTH, _TIED): 37.5,
    (_EIGHTH, _DOTTED): 37.5,
    (_EIGHTH, _HIDDEN): 37.5,
    (_EIGHTH, _EIGHTH): 25.0,
    (_QUARTER, _EIGHTH): 37.5,
    (_REST, _EIGHTH): 62.5,
    (_TIED_REST, _EIGHTH): 25.0,
    (_HIDDEN, _BARLINE): 35.0,
}

_MARK_RESERVE = 7.0
_NEUTRAL_DECORATIONS = frozenset({"p", "mp", "mf", "f", "ff", "fff"})


def _classify(event: MusicEvent) -> str | None:
    """Map an event onto its cell-model class, or ``None`` if unsupported."""
    kind = event.kind
    if kind == MusicTokenKind.BARLINE:
        return _BARLINE
    if kind == MusicTokenKind.HIDDEN_REST:
        return _HIDDEN
    tied = _tied_forward(event)
    if kind == MusicTokenKind.REST:
        return _TIED_REST if tied else _REST
    if kind != MusicTokenKind.NOTE:
        return None
    if tied:
        return _TIED
    if event.duration_dots > 0:
        return _DOTTED
    if event.duration_slashes > 0:
        return _EIGHTH
    return _QUARTER


def _tied_forward(event: MusicEvent) -> bool:
    return (event.render_code or event.code or "").rstrip().endswith("~")


def _classes(row: list[LayoutEvent]) -> list[str] | None:
    """Admit only ordinary rows with neutral marks and pre-bar placeholders."""
    if (len(row) < 4 or row[-1].event.kind != MusicTokenKind.BARLINE
            or row[0].event.kind not in (MusicTokenKind.NOTE, MusicTokenKind.REST)):
        return None
    classes = []
    for index, item in enumerate(row):
        if item.event.index < 0 and item.event.kind == MusicTokenKind.HIDDEN_REST:
            if row[index + 1].event.kind != MusicTokenKind.BARLINE:
                return None
        elif item.projection_kind != "ordinary" or not _NEUTRAL_DECORATIONS.issuperset(
            item.event.decorations
        ):
            return None
        kind = _classify(item.event)
        if kind is None:
            return None
        classes.append(kind)
    return classes


def _share_mark(
    row: list[LayoutEvent], reserves: list[float], index: int, tied: bool,
) -> None:
    reserves[index - 1] += _MARK_RESERVE
    if tied:
        while index < len(reserves) and _tied_forward(row[index].event):
            index += 1
        if index < len(reserves):
            reserves[index] -= _MARK_RESERVE


def reproject_legacy_cell_rows(
    events: list[LayoutEvent],
    *,
    left: float,
    right: float,
) -> bool:
    """Only consider ordinary rows. Never expand or partially apply a failed fit."""
    by_line: dict[int, list[LayoutEvent]] = {}
    for item in events:
        by_line.setdefault(item.line, []).append(item)
    rows: list[list[LayoutEvent]] = []
    weights, reserves = [], []
    # Index each measure once. Marks apply to all matching signatures including their own.
    matches: dict[tuple[int, tuple[str, ...]], list[tuple[int, int]]] = {}
    for line in sorted(by_line):
        row = sorted(by_line[line], key=lambda item: item.slot)
        types = _classes(row)
        if types is None:
            continue
        try:
            weights.append([_CELL_WEIGHTS[edge] for edge in pairwise(types)])
        except KeyError:
            return False
        start = 0
        for number, bar in enumerate(row_barline_indices(row)):
            key = number, tuple(types[start:bar + 1])
            matches.setdefault(key, []).append((len(rows), start))
            start = bar + 1
        rows.append(row)
        reserves.append([0.0] * (len(row) - 1))
    if len(rows) < 2 or right <= left:
        return False

    mark_count = 0
    for (_, signature), members in matches.items():
        for voice, start in members:
            for col in range(len(signature)):
                source = rows[voice][start + col].event
                if source.grace_reservation <= 0 or start + col == 0:
                    continue
                mark_count += 1
                for other, offset in members:
                    target = offset + col
                    if target:
                        _share_mark(rows[other], reserves[other], target, _tied_forward(source))

    scale = compression_scale(right - left - _MARK_RESERVE * mark_count, max(map(sum, weights)))
    if not 0.0 < scale <= 1.0:
        return False

    for row, steps, fixed in zip(rows, weights, reserves, strict=True):
        cursor = row[0].x = float(left)
        for i, item in enumerate(row[1:-1]):
            cursor += steps[i] * scale + fixed[i]
            item.x = cursor
        row[-1].x = float(right)
    return True


__all__ = ["reproject_legacy_cell_rows"]

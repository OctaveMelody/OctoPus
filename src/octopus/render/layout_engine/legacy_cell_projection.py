"""Joint legacy cell projection for multi-row ordinary systems.

Reference oracle decode (2026-09-06, probe series recorded in
IMPLEMENTATION_PLAN.md item 18): when a visual system's rows fall back to
the ordinary projection, the reference does not weight each row by note
duration independently.  It lays every row out from a shared table of
class-based cell widths and then scales the whole system:

* the gap after an event carries a natural weight that depends only on the
  class pair (previous event class, next event class); dotted notes are
  worth 50, barlines 35, tied events 25, plain quarter rests 62.5 and so on;
* an unquoted ``[n]`` bracket mark reserves 7 units on the marked note's
  incoming gap; when the marked note is tied, the reservation is paid back
  on the first gap after the tie group ends (the reference keeps the mark
  inside the beat it belongs to);
* marks are shared across rows whose measures carry the same event-class
  signature, so both rows of a system indent identically; sharing is
  self-inclusive (a mark also reserves on its own row's matching column) —
  the only engaging corpus system (Looking-Back p1 sys2, spy-verified: 548
  calls, one engagement) carries marks on one row only, so the
  both-rows-marked case is unverified against REF; probe before trusting it
* the whole system is scaled by ``k = (L - c) / W`` where ``W`` is the
  largest row weight sum plus an absorber allowance of 25 and
  ``c = -14 + 7 * mark_count``;
* the final gap of each row absorbs the remainder so the last barline sits
  exactly on the system's right edge.

The pass only engages when every row of the system uses the ordinary
projection (catalog-grace template rows are stamped separately), there are
at least two rows, every event classifies into the table, and the computed
scale is at most one; anything else is left untouched.
"""

from __future__ import annotations

from itertools import pairwise

from ...model.model_normalize import MusicEvent
from ...parser.ast import MusicTokenKind
from ..core.layout_types import LayoutEvent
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

# Extra weight the final (absorbing) gap of a row contributes to W.
_ABSORBER_EXTRA = 25.0
# Constant offset applied to the system's available length before scaling.
_BASE_OFFSET = -14.0
# Width reserved by one unquoted bracket mark.
_MARK_RESERVE = 7.0
# The cell model is a compression model; never expand beyond natural width.
_MAX_SCALE = 1.0

# Dynamics are the only decorations observed to be width-neutral in the
# decoded systems; anything else declines the pass.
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


def _tie_group_end(row: list[LayoutEvent], start: int) -> int:
    """Last index of the forward-tie run starting at ``start``.

    Degenerate case: if ``row[start]`` is not tied forward, returns
    ``start`` unchanged (a one-event "group"); callers must guard with
    ``_tied_forward``. Note the stricter endswith-``~`` test — the
    shared-grace walk uses a substring check instead; the only corpus
    event with a mid-code ``~`` (Autumn-Cicada p1 sys1, code ``1(~/``)
    is not a grace host, so the divergence is dormant.
    """
    index = start
    while index < len(row) - 1 and _tied_forward(row[index].event):
        index += 1
    return index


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


def reproject_legacy_cell_rows(
    events: list[LayoutEvent],
    *,
    left: float,
    right: float,
) -> bool:
    """Re-project a system's ordinary rows with the legacy cell model.

    Returns ``True`` when the model engaged and rewrote row positions.
    """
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
        for i, start in members:
            for col in range(len(signature)):
                item = rows[i][start + col]
                if item.event.grace_reservation <= 0 or start + col == 0:
                    continue
                mark_count += 1
                for j, other_start in members:
                    target = other_start + col
                    if not target:
                        continue
                    reserves[j][target - 1] += _MARK_RESERVE
                    if _tied_forward(item.event):
                        end = _tie_group_end(rows[j], target)
                        if end < len(rows[j]) - 1:
                            reserves[j][end] -= _MARK_RESERVE

    system_weight = max(sum(row_weights) + _ABSORBER_EXTRA for row_weights in weights)
    offset = _BASE_OFFSET + _MARK_RESERVE * mark_count
    scale = (right - left - offset) / system_weight
    if not 0.0 < scale <= _MAX_SCALE:
        return False

    for row, row_weights, row_reserves in zip(rows, weights, reserves, strict=True):
        row[0].x = float(left)
        row[-1].x = float(right)
        running_x = float(left)
        for index in range(len(row) - 2):
            running_x += row_weights[index] * scale + row_reserves[index]
            row[index + 1].x = running_x
    return True


__all__ = ["reproject_legacy_cell_rows"]

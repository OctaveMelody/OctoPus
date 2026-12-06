"""Shared assembly tail for the DSB shadow-grid recognizers (opt1-shadow engine).

The four recognizers (complete-midrow, coherent-mixed, alternating-dual-verse,
four-row-six-measure; see SHARED_SHADOW_UNIFICATION_DESIGN_20261204.md) differ in
detection, hidden-offset law, and reserve arithmetic — all of which stay with each
recognizer. What this module owns is the identical tail they all run: materialize the
visible grid rows, project visible+shadow through ``project_shared_grid``, refuse
systems without barline offsets, and compute the shared boundary maps.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from octopus.render.core.layout_types import LayoutEvent
from octopus.render.layout_engine.grid.beat_grid import (
    GridEventKey,
    SharedGridProjection,
    SharedGridRow,
    project_shared_grid,
)

from ....parser.ast import MusicTokenKind
from .models import DsbShadowGridProjection, LyricTextByVoice

DSB_BOUNDARY_RESERVE = Fraction(20)

Adjustment = Callable[..., Fraction]


@dataclass(frozen=True, slots=True)
class ShadowUnion:
    """One projected visible+shadow union with its shared boundary maps."""

    projection: SharedGridProjection
    visible_event_adjustments: dict
    barline_adjustments: tuple[Fraction, ...]


def visible_shared_rows(
    rows: Sequence[Sequence[LayoutEvent]],
    lyric_text_by_voice: LyricTextByVoice | None = None,
) -> tuple[SharedGridRow, ...]:
    """Wrap raw layout rows as visible grid rows (no lyrics unless provided)."""
    lyrics = lyric_text_by_voice or {}
    return tuple(
        SharedGridRow(
            row[0].voice,
            tuple(item.event for item in row),
            lyrics.get(row[0].voice, {}),
        )
        for row in rows
    )


def natural_anchor_kept(anchor_index: int, anchor: LayoutEvent) -> bool:
    """Whether an `&dsb_a` anchor contributes a boundary anchor ordinal.

    A row-initial ``|n``-carrying anchor is the notation's own line-start bar,
    not a block boundary, and gets no reserve (both callers shared this rule).
    """
    return anchor_index > 0 or not (anchor.event.code or "").startswith("|n")


def _boundary_adjustment(
    barline_ordinal: int,
    *,
    after_current_barline: bool,
    anchor_ordinals: set[int],
    close_ordinals: set[int],
) -> Fraction:
    anchors = sum(
        anchor < barline_ordinal
        or after_current_barline and anchor == barline_ordinal
        for anchor in anchor_ordinals
    )
    closes = sum(close <= barline_ordinal for close in close_ordinals)
    return DSB_BOUNDARY_RESERVE * (anchors + closes)


def _boundary_maps(
    visible_rows: tuple[SharedGridRow, ...],
    rows: Sequence[Sequence[LayoutEvent]],
    projection: SharedGridProjection,
    adjustment: Adjustment,
) -> tuple[dict, tuple[Fraction, ...]]:
    """Shared visible/barline boundary-adjustment assembly for shadow unions."""
    visible_event_adjustments: dict = {}
    for grid_row, row in zip(visible_rows, rows, strict=True):
        barline_ordinal = -1
        for item in row:
            if item.event.kind == MusicTokenKind.BARLINE:
                barline_ordinal += 1
                continue
            key = GridEventKey.for_event(item.event, grid_row.voice_index)
            visible_event_adjustments[key] = adjustment(
                barline_ordinal, after_current_barline=True
            )
    barline_adjustments = tuple(
        adjustment(ordinal, after_current_barline=False)
        for ordinal in range(len(projection.barline_x_offsets))
    )
    return visible_event_adjustments, barline_adjustments


def closes_adjustment(
    *, anchor_ordinals: set[int], close_ordinals: set[int]
) -> Adjustment:
    """The standard anchor/close boundary law as a callable."""

    def adjustment(barline_ordinal: int, *, after_current_barline: bool) -> Fraction:
        return _boundary_adjustment(
            barline_ordinal,
            after_current_barline=after_current_barline,
            anchor_ordinals=anchor_ordinals,
            close_ordinals=close_ordinals,
        )

    return adjustment


def project_shadow_union(
    *,
    visible_rows: tuple[SharedGridRow, ...],
    rows: Sequence[Sequence[LayoutEvent]],
    shadow_rows: Sequence[SharedGridRow],
    adjustment: Adjustment,
) -> ShadowUnion | None:
    """Project the union and boundary maps; ``None`` when the grid has no bars."""
    projection = project_shared_grid((*visible_rows, *shadow_rows))
    if not projection.barline_x_offsets:
        return None
    visible_event_adjustments, barline_adjustments = _boundary_maps(
        visible_rows, rows, projection, adjustment
    )
    return ShadowUnion(projection, visible_event_adjustments, barline_adjustments)


def assemble_shadow_projection(
    union: ShadowUnion,
    *,
    hidden_event_offsets: Mapping,
    total_reserve: Fraction,
    hidden_event_right_pins: frozenset = frozenset(),
    visible_event_offsets: Mapping | None = None,
) -> DsbShadowGridProjection:
    """Final immutable result assembly shared by all four recognizers."""
    return DsbShadowGridProjection(
        projection=union.projection,
        visible_event_adjustments=MappingProxyType(union.visible_event_adjustments),
        barline_adjustments=union.barline_adjustments,
        hidden_event_offsets=MappingProxyType(hidden_event_offsets),
        total_reserve=total_reserve,
        hidden_event_right_pins=hidden_event_right_pins,
        visible_event_offsets=(
            MappingProxyType(visible_event_offsets)
            if visible_event_offsets is not None
            else MappingProxyType({})
        ),
    )

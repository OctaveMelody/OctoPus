"""Projection-plan builders for event-keyed shared grids."""

from __future__ import annotations

from collections.abc import Sequence

from octopus.render.core.layout_types import LayoutEvent, PageMetrics
from octopus.render.layout_engine.grid.beat_grid import (
    SharedGridRow,
    compression_scale,
    project_shared_grid,
)
from octopus.render.layout_engine.grid.shared_grid_policies import majority_partition

from .alternating_dsb_shadow_grid import build_trailing_dsb_shadow_grid
from .dsb_shadow_grid import build_interior_dsb_shadow_grid
from .models import LyricTextByVoice, SharedProjectionPlan, SharedProjectionRequest


def build_grid_plan(
    rows: list[list[LayoutEvent]], metrics: PageMetrics, left: float, *,
    direct: bool,
    hidden: Sequence[LayoutEvent],
    lyrics: LyricTextByVoice,
    grid_lyrics: LyricTextByVoice,
) -> SharedProjectionPlan | None:
    """Try ordinary columns, then temporary voices. Each has a different scale contract."""
    right = float(metrics.width - metrics.margin_right + 3)
    shadow = None
    denominators: tuple[float, ...] = ()
    projection = None
    if direct:
        sources = tuple(
            SharedGridRow(
                row[0].voice, tuple(i.event for i in row), grid_lyrics.get(row[0].voice, {})
            )
            for row in rows
        )
        projection = project_shared_grid(
            sources, majority_beat_shape=majority_partition(rows, grid_lyrics)
        )
    if projection is not None and projection.barline_x_offsets:
        lyrics = grid_lyrics
        left += projection.grace_left_delta
        scale = compression_scale(
            right - left - projection.grace_reservation_total, float(projection.natural_width)
        )
    else:
        if not hidden:
            return None
        events = tuple(hidden)
        shadow = build_interior_dsb_shadow_grid(rows, events)
        if shadow is None:
            lyrics = grid_lyrics
            shadow = build_trailing_dsb_shadow_grid(
                rows, events, left=left, lyric_text_by_voice=lyrics
            )
        if shadow is None:
            return None
        projection = shadow.projection
        denominator = float(projection.natural_width + shadow.total_reserve + 25)
        scale = (right - left + 14.0) / denominator
        if scale >= 20.0 / 13.0:
            return None
        denominators = (denominator,) * len(rows)
    request = SharedProjectionRequest(
        rows=rows,
        profiles=[],
        reconciled_widths=[],
        metrics=metrics,
        left=left,
        origin_offset=left - metrics.note_start_x,
        lyric_text_by_voice=lyrics,
        shared_grace_raw={},
        skip_indices_by_row=[frozenset() for _ in rows],
        shared_leading_accidental_reserve=0.0,
    )
    return SharedProjectionPlan(
        request=request,
        reconciled_widths=[],
        grace_timeline=(),
        profile_denominators=denominators,
        right=right,
        scale=scale,
        shared_anchor_offset=0.0,
        uses_measure_origin_spacing=False,
        grid_projection=projection,
        grid_owned=True,
        dsb_shadow_grid=shadow,
    )


__all__ = ["build_grid_plan"]

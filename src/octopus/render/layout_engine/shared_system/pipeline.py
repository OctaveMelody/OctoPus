"""Ordered shared-system layout pipeline."""

from __future__ import annotations

from dataclasses import dataclass, replace

from octopus.render.core.layout_types import PageMetrics
from octopus.render.layout_engine.grid.shared_grid_policies import uses_four_beat_refinement_grid
from octopus.render.layout_engine.rows.sparse_projection import (
    project_sparse_leading_rows_from_continuation,
)

from .admission import admit_shared_system
from .authority import resolve_profile_widths
from .classification import classify_shared_system
from .grid_projection_plans import build_grid_plan
from .models import (
    SharedProjectionPolicy,
    SharedSystemRequest,
)
from .profile_building import build_shared_raw_profiles
from .projection import (
    SharedProjectionPlan,
    SharedProjectionRequest,
    build_shared_projection_plan,
    project_shared_system,
    relative_origin_offset,
)


@dataclass(frozen=True, slots=True)
class SharedSystemPipelineRequest:
    system: SharedSystemRequest
    metrics: PageMetrics
    primary_system_verse_count: int = 0


def run_shared_system_pipeline(
    request: SharedSystemPipelineRequest,
) -> SharedProjectionPlan | None:
    """Admit and classify, then try event grids before the intrinsic reserve pipeline."""
    metrics, system = request.metrics, request.system
    left, primary_system_verse_count = system.left, request.primary_system_verse_count
    admission = admit_shared_system(system, time_sig=metrics.time_sig)
    if admission is None:
        return None
    classification = classify_shared_system(
        admission, system, metrics.time_sig, primary_system_verse_count,
    )
    if classification is None:
        return None
    rows = list(admission.grid.rows)
    lyrics = admission.lyric_text_by_voice
    grid_lyrics = system.grid_lyric_text_by_voice or lyrics
    direct = admission.grid.direct(left, metrics.time_sig, grid_lyrics)
    plan = build_grid_plan(
        rows, metrics, left, direct=direct, hidden=system.hidden_events,
        lyrics=lyrics, grid_lyrics=grid_lyrics,
    )
    if plan is not None:
        project_shared_system(plan)
        return plan

    if classification.uses_primary_dual_verse_compound_grid and classification.same_rhythm:
        primary = grid_lyrics.get(rows[0][0].voice, {})
        if any(any(texts[1:]) for texts in primary.values()):
            lyrics = {row[0].voice: grid_lyrics.get(row[0].voice, {}) for row in rows}
            admission = replace(admission, lyric_text_by_voice=lyrics)
    raw = build_shared_raw_profiles(admission, classification, metrics=metrics, left=left)
    policy = raw.policy
    profiles, widths, parallel = resolve_profile_widths(
        rows, raw, admission, classification, metrics, left, primary_system_verse_count,
    )
    projection_policy = SharedProjectionPolicy(
        mixed_origin_four_voice_grid=admission.mixed_origin_four_voice_grid,
        uses_primary_lyric_parallel_grid=parallel,
        uses_compound_aligned_two_voice_lyric_grid=(
            policy.uses_compound_aligned_two_voice_lyric_grid
        ),
        uses_compact_four_voice_grid=policy.uses_compact_four_voice_grid,
        uses_shared_first_onset_grace_anchor=admission.uses_shared_first_onset_grace_anchor,
        first_onset_grace_anchor_width=admission.first_onset_grace_anchor_width,
        uses_four_beat_refinement_grid=uses_four_beat_refinement_grid(rows),
    )
    plan = build_shared_projection_plan(
        SharedProjectionRequest(
            rows=rows,
            profiles=profiles,
            reconciled_widths=widths,
            metrics=metrics,
            left=left,
            origin_offset=relative_origin_offset(left, metrics),
            lyric_text_by_voice=lyrics,
            shared_grace_raw=admission.grace_raw_by_voice,
            skip_indices_by_row=list(raw.skip_indices_by_row),
            shared_leading_accidental_reserve=classification.shared_leading_accidental_reserve,
            policy=projection_policy,
        )
    )
    if plan is None:
        return None
    project_shared_system(plan)
    if admission.uses_leading_two_voice_grid:
        project_sparse_leading_rows_from_continuation(
            list(admission.voice_rows),
            metrics=metrics,
            left=left,
            lyric_text_by_voice={voice: dict(text) for voice, text in lyrics.items()},
        )
    return plan


__all__ = ["SharedSystemPipelineRequest", "run_shared_system_pipeline"]

"""Shared-system denominator planning and coordinate projection."""

from __future__ import annotations

from fractions import Fraction
from math import fsum

from octopus.render.core.layout_types import LayoutEvent, PageMetrics
from octopus.render.layout_engine.grid.beat_grid import GridEventKey
from octopus.render.layout_engine.grid.shared_grid_policies import (
    synthetic_hidden_rest_pre_barline_release_index,
    uses_compound_tied_grace_beat_expiry,
    uses_widest_compound_lyric_denominator,
)
from octopus.render.layout_engine.hidden.hidden_streams import event_duration_fraction
from octopus.render.layout_engine.rows.projection import project_interval_prefix
from octopus.render.layout_engine.spacing.system_spacing import VOICE_GROUP_GUTTER

from ....parser.ast import MusicTokenKind
from .dotted_tail_alignment import align_elevated_dotted_tail_subdivision
from .dsb_continuation_widths import compute_dsb_continuation_widths
from .dsb_gap_reserves import apply_dsb_gap_reserves
from .dsb_multiblock_widths import hook_grid_rejected
from .grace_alignment import align_host_local_grace_measure_onsets
from .models import SharedProjectionPlan, SharedProjectionRequest
from .shared_grace import (
    shared_grace_cursor_width,
    shared_grace_denominator_adjustment,
    shared_grace_timeline,
)
from .trailing_dsb import apply_trailing_dsb_sustain_reserve

SHARED_DSB_PLACEHOLDER_RESERVE = 45.0


def relative_origin_offset(left: float, metrics: PageMetrics) -> float:
    """Return the shared origin relative to the ordinary note origin."""

    return left - metrics.note_start_x


def build_shared_projection_plan(
    request: SharedProjectionRequest,
) -> SharedProjectionPlan | None:
    policy = request.policy
    rows = request.rows
    base_widths = apply_trailing_dsb_sustain_reserve(
        rows,
        request.reconciled_widths,
        profiles=request.profiles,
        lyric_text_by_voice=request.lyric_text_by_voice,
        time_sig=request.metrics.time_sig,
    )
    # The DSB gap reserves must run after the family-specific boundary
    # clearances (the second-ending continuation reserve in terminal policies
    # and the trailing-sustain reserve above) so their max() semantics never
    # double-count a barline gap that is already reserved.
    profiles, base_widths = apply_dsb_gap_reserves(
        rows,
        base_widths,
        request.profiles,
        four_beat_refinement_owned=policy.uses_four_beat_refinement_grid,
    )
    reconciled_widths = [
        _apply_shared_dsb_nested_tie_reserves(row, row_interval_widths)
        for row, row_interval_widths in zip(rows, base_widths, strict=True)
    ]
    dsb_union_widths = compute_dsb_continuation_widths(rows)
    if dsb_union_widths is not None:
        reconciled_widths = dsb_union_widths[0]
    leading_pickup_slot_width = 0.0
    if policy.mixed_origin_four_voice_grid:
        authority = next(i for i, r in enumerate(rows) if r[0].x != request.left)
        if pickup := reconciled_widths[authority]:
            leading_pickup_slot_width = pickup[0]
    uses_compound_tied_grace_expiry = uses_compound_tied_grace_beat_expiry(
        rows,
        uses_primary_lyric_parallel_grid=policy.uses_primary_lyric_parallel_grid,
        uses_compound_aligned_two_voice_lyric_grid=(
            policy.uses_compound_aligned_two_voice_lyric_grid
        ),
    )
    grace_timeline = shared_grace_timeline(
        rows,
        request.shared_grace_raw,
        tied_expiry_beat=Fraction(3, 2) if uses_compound_tied_grace_expiry else None,
    )
    fixed_grace_width = sum(reserve.width for reserve in grace_timeline)
    profile_denominators = tuple(
        fsum(
            (
                *denominator_row_widths,
                profile.terminal_width,
                profile.final_bar_width,
                profile.denominator_adjustment,
            )
        )
        for denominator_row_widths, profile in zip(reconciled_widths, profiles, strict=True)
    )
    uses_widest_compound_denominator = uses_widest_compound_lyric_denominator(
        rows,
        profile_denominators,
        uses_primary_lyric_parallel_grid=policy.uses_primary_lyric_parallel_grid,
        uses_compound_aligned_two_voice_lyric_grid=(
            policy.uses_compound_aligned_two_voice_lyric_grid
        ),
    )
    primary = (
        policy.uses_primary_modified_ending_grid
        or policy.uses_primary_parallel_voice_denominator
        or policy.uses_dominant_primary_lyric_grid
        or policy.uses_primary_lyric_parallel_grid
        or policy.uses_two_voice_tied_response_lyric_grid
    )
    denominator = (
        profile_denominators[0]
        if primary and not uses_widest_compound_denominator
        else max(profile_denominators, default=0.0)
    )
    denominator -= shared_grace_denominator_adjustment(rows, request.shared_grace_raw)
    denominator -= leading_pickup_slot_width / 10.0
    denominator += request.shared_leading_accidental_reserve
    if policy.mixed_origin_four_voice_grid:
        denominator += SHARED_DSB_PLACEHOLDER_RESERVE * sum(
            item.block == "dsb-placeholder" for row in rows for item in row
        )
    if policy.primary_call_response_starts_with_two_rests:
        denominator -= 9.0
    if (
        policy.uses_compound_aligned_two_voice_lyric_grid
        and not grace_timeline
        and any(
            {index, index + 1} <= skip_indices
            and any(
                any(
                    request.lyric_text_by_voice.get(row[0].voice, {}).get(
                        (later.event.span.start.line, later.event.index), ()
                    )
                )
                for later in row[index + 2 :]
            )
            for row, skip_indices in zip(rows, request.skip_indices_by_row, strict=True)
            for index in skip_indices
        )
    ):
        denominator -= 9.0
    right = float(request.metrics.width - request.metrics.margin_right + 3)
    scale_numerator = right - request.left - fixed_grace_width
    if dsb_union_widths is None or not dsb_union_widths[2]:
        scale_numerator += 14.0
    if dsb_union_widths is not None:
        denominator = dsb_union_widths[1]
        profile_denominators = (denominator,) * len(rows)
    if denominator <= 0:
        return None
    scale = scale_numerator / denominator
    if policy.uses_shared_first_onset_grace_anchor:
        shared_anchor_offset = policy.first_onset_grace_anchor_width
    elif policy.mixed_origin_four_voice_grid:
        shared_anchor_offset = leading_pickup_slot_width * scale / 2.0
    elif request.shared_leading_accidental_reserve:
        shared_anchor_offset = request.shared_leading_accidental_reserve * scale / 2.0
    else:
        shared_anchor_offset = 0.0
    if hook_grid_rejected(dsb_union_widths, rows, scale, shared_anchor_offset):
        return None
    return SharedProjectionPlan(
        request=request,
        reconciled_widths=reconciled_widths,
        grace_timeline=grace_timeline,
        profile_denominators=profile_denominators,
        right=right,
        scale=scale,
        shared_anchor_offset=shared_anchor_offset,
        uses_measure_origin_spacing=(
            policy.uses_compact_four_voice_grid or request.origin_offset > VOICE_GROUP_GUTTER
        ),
        dsb_union_grid=dsb_union_widths is not None,
    )


def project_shared_system(plan: SharedProjectionPlan) -> None:
    if plan.grid_owned and plan.grid_projection is not None:
        _project_grid_owned_system(plan)
        _stamp_projection_scale(plan)
        return
    request = plan.request
    policy = request.policy
    rows = request.rows
    origin = request.left + plan.shared_anchor_offset
    compensated = not plan.uses_measure_origin_spacing or policy.uses_compact_four_voice_grid
    for row, widths in zip(rows, plan.reconciled_widths, strict=True):
        row[0].x = measure_left = origin
        measure_start = 0
        onset = Fraction()
        parallels = rows if policy.uses_primary_lyric_parallel_grid else [row]
        for index, item in enumerate(row[1:-1], 1):
            onset += event_duration_fraction(row[index - 1].event)
            bar = item.event.kind == MusicTokenKind.BARLINE
            base = project_interval_prefix(
                widths,
                origin=measure_left,
                scale=plan.scale,
                start=measure_start,
                end=index,
                summation="compensated" if compensated else "legacy",
            )
            # A measure origin never includes fixed grace or closer offsets.
            if bar and plan.uses_measure_origin_spacing:
                measure_left, measure_start = base, index
            item.x = base + shared_grace_cursor_width(
                plan.grace_timeline, voice=row[0].voice, onset=onset, at_barline=bar
            )
            if (
                not policy.uses_single_lyric_aligned_slot_grid
                and item.event.duration_slashes
                and ")" in item.event.code
                and any(
                    index < len(r)
                    and r[index - 1].event.accidental is not None
                    and r[index - 1].event.duration_slashes
                    for r in parallels
                )
            ):
                item.x -= 3.6 * plan.scale
        row[-1].x = plan.right
    align_host_local_grace_measure_onsets(plan)
    align_elevated_dotted_tail_subdivision(plan)
    _stamp_projection_scale(plan)


def _stamp_projection_scale(plan: SharedProjectionPlan) -> None:
    kind = "grid" if plan.grid_owned else "shared"
    for row in plan.request.rows:
        for item in row:
            item.projection_scale = plan.scale
            item.projection_kind = kind


def _grid_x_for_item(plan: SharedProjectionPlan, item: LayoutEvent, ordinal: int) -> float | None:
    grid, shadow = plan.grid_projection, plan.dsb_shadow_grid
    if grid is None:
        return None
    if item.event.kind == MusicTokenKind.BARLINE:
        if ordinal >= len(grid.barline_x_offsets):
            return None
        offset = grid.barline_x_offsets[ordinal]
        if shadow is not None:
            offset += shadow.barline_adjustments[ordinal]
        grace = grid.barline_grace_shifts.get((item.voice, ordinal), 0)
    else:
        key = GridEventKey.for_event(item.event, item.voice)
        if shadow is not None and key in shadow.visible_event_offsets:
            offset = shadow.visible_event_offsets[key]
        elif key in grid.event_x_offsets:
            offset = grid.event_x_offsets[key]
            if shadow is not None:
                offset += shadow.visible_event_adjustments.get(key, Fraction())
        else:
            return None
        grace = grid.event_grace_shifts.get(key, 0)
    return plan.request.left + float(offset) * plan.scale + grace


def _project_grid_owned_system(plan: SharedProjectionPlan) -> None:
    for row in plan.request.rows:
        ordinal = 0
        for item_index, item in enumerate(row):
            bar = item.event.kind == MusicTokenKind.BARLINE
            if bar and item_index == len(row) - 1:
                # A cross-barline span can put the final bar beyond the grid.
                item.x = item.style_x = plan.right
                continue
            projected = _grid_x_for_item(plan, item, ordinal)
            ordinal += int(bar)
            if projected is None:
                if item.event.kind == MusicTokenKind.GRACE_GROUP and item_index:
                    projected = row[item_index - 1].x
                else:
                    raise RuntimeError(
                        "grid-owned system has an unmapped event "
                        f"(voice={item.voice}, kind={item.event.kind.value}, "
                        f"code={item.event.code!r}, index={item_index}); extend the shared "
                        "grid model instead of falling back to a predecessor position"
                    )
            item.x = item.style_x = projected
        release_index = synthetic_hidden_rest_pre_barline_release_index(row)
        if release_index is not None:
            for item in row[release_index:-1]:
                item.x -= 7.0
                item.style_x = item.x


def _apply_shared_dsb_nested_tie_reserves(
    row: list[LayoutEvent], interval_widths: tuple[float, ...]
) -> tuple[float, ...]:
    if not any(item.block == "dsb-tail" for item in row):
        return interval_widths
    adjusted = list(interval_widths)
    for index, item in enumerate(row[:-1]):
        if index >= len(adjusted):
            break
        tie_roles = tuple(role for role in item.event.construct_roles if ":tie:" in role)
        next_tie_roles = tuple(
            role for role in row[index + 1].event.construct_roles if ":tie:" in role
        )
        if row[index + 1].block == "dsb-tail" and any(
            role.endswith(":start") for role in tie_roles
        ):
            adjusted[index] += 9.0
        elif len(tie_roles) >= 2 and (
            any(role.endswith(":start") for role in tie_roles)
            or sum(role.endswith(":end") for role in next_tie_roles) >= 2
        ):
            adjusted[index] += 3.6
    return tuple(adjusted)


__all__ = [
    "SharedProjectionPlan",
    "SharedProjectionRequest",
    "build_shared_projection_plan",
    "project_shared_system",
    "relative_origin_offset",
]

"""Ordered coordinate projection for one planned syllabic row."""

from __future__ import annotations

from math import fsum

from ...core.layout_widths import BZ_OVERLAY_CLEARANCE
from ..rows.projection import place_row
from .event_corrections import apply_semantic_corrections
from .models import SyllabicProjectionPlan


def project_syllabic_row(plan: SyllabicProjectionPlan) -> None:
    request, profile = plan.request, plan.profile
    row = request.row
    first = request.left + plan.leading_width * plan.scale + plan.grace.active_widths[0]
    terminal = request.right
    if request.ragged:
        width = plan.leading_width + fsum(profile.interval_widths) + profile.raw_terminal_width
        terminal = request.left + width * plan.scale
    middle = (_prefix_position(plan, i) for i in range(1, len(row) - 1))
    place_row(row, [first, *middle, terminal], plan.scale, "syllabic")
    for index in range(1, len(row) - 1):
        apply_semantic_corrections(plan, index)


def _prefix_position(plan: SyllabicProjectionPlan, index: int) -> float:
    request, grace = plan.request, plan.grace
    prefix_width = fsum(plan.profile.interval_widths[:index])
    grace_width = grace.active_widths[index]
    step = 9.0 * plan.scale
    connector_width = step * sum(i < index for i in grace.fixed_lyric_connector_positions)
    dotted_width = step * sum(i <= index for i in grace.dotted_hook_positions)
    dsb_width = 14.4 * plan.scale * sum(i <= index for i in grace.dsb_anchor_positions)
    bz_width = BZ_OVERLAY_CLEARANCE * plan.scale * sum(
        i <= index for i in plan.bz_overlay_positions
    )
    scaled_prefix = (
        (plan.leading_width + prefix_width) * plan.distributed_width / grace.intrinsic_width
        if request.requested_scale is None
        else (plan.leading_width + prefix_width) * plan.scale
    )
    return (
        request.left
        + scaled_prefix
        + grace_width
        + connector_width
        + dotted_width
        + dsb_width
        - bz_width
    )


__all__ = ["project_syllabic_row"]

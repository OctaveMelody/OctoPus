"""Ordered coordinate projection for one planned syllabic row."""

from __future__ import annotations

from math import fsum

from ...core.layout_widths import BZ_OVERLAY_CLEARANCE
from .event_corrections import apply_semantic_corrections
from .models import SyllabicProjectionPlan


def project_syllabic_row(plan: SyllabicProjectionPlan) -> None:
    row = plan.request.row
    cursor = row[0].x
    expired: set[int] = set()
    for index, item in enumerate(row[1:-1], start=1):
        # A local correction moves the glyph, never the next event's cursor.
        if plan.iterative:
            cursor = _advance_cursor(plan, cursor, expired, index)
            item.x = cursor
        else:
            item.x = _prefix_position(plan, index)
        apply_semantic_corrections(plan, index)
        item.style_x = plan.style_positions[index]
    _project_terminal(plan)
    for item in row:
        item.projection_scale = plan.scale
        item.projection_kind = "syllabic"


def _advance_cursor(
    plan: SyllabicProjectionPlan, cursor: float, expired: set[int], index: int
) -> float:
    grace = plan.grace
    cursor += plan.profile.interval_widths[index - 1] * plan.scale
    if index - 1 in grace.fixed_lyric_connector_positions:
        cursor += 9.0 * plan.scale
    if index in grace.dotted_hook_positions:
        cursor += 9.0 * plan.scale
    if index in grace.dsb_anchor_positions:
        cursor += 14.4 * plan.scale
    if index in plan.bz_overlay_positions:
        cursor -= BZ_OVERLAY_CLEARANCE * plan.scale
    cursor += grace.width_by_position.get(index, 0.0)
    newly_expired = {
        position
        for position in grace.width_by_position
        if position not in expired
        and (
            position in grace.expiry_by_position
            and grace.rhythmic_onsets[index] >= grace.expiry_by_position[position]
            or grace.replacement_by_position.get(position) == index
        )
    }
    cursor -= sum(grace.width_by_position[position] for position in newly_expired)
    expired.update(newly_expired)
    return cursor


def _prefix_position(plan: SyllabicProjectionPlan, index: int) -> float:
    request, grace = plan.request, plan.grace
    prefix_width = fsum(plan.profile.interval_widths[:index])
    grace_width = grace.cursor_width(index, len(request.row))
    connector_width = (
        9.0
        * plan.scale
        * sum(position < index for position in grace.fixed_lyric_connector_positions)
    )
    dotted_width = (
        9.0 * plan.scale * sum(position <= index for position in grace.dotted_hook_positions)
    )
    dsb_width = (
        14.4 * plan.scale * sum(position <= index for position in grace.dsb_anchor_positions)
    )
    bz_width = (
        BZ_OVERLAY_CLEARANCE
        * plan.scale
        * sum(position <= index for position in plan.bz_overlay_positions)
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


def _project_terminal(plan: SyllabicProjectionPlan) -> None:
    request = plan.request
    profile = plan.profile
    request.row[-1].x = (
        request.left
        + (plan.leading_width + fsum(profile.interval_widths) + profile.raw_terminal_width)
        * plan.scale
        if request.ragged
        else request.right
    )
    request.row[-1].style_x = plan.style_positions[-1]


__all__ = ["project_syllabic_row"]

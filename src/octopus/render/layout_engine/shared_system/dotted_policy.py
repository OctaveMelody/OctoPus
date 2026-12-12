"""Measured dotted reserve mutation for shared systems."""

from __future__ import annotations

from dataclasses import replace

from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..dotted.shared_dotted_reserves import (
    shared_dotted_system_reserve,
)
from ..keys import source_event_key
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import apply_measured_reserves
from .models import LyricTextByVoice


def apply_shared_dotted_system_reserve(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    reconciled_widths: list[tuple[float, ...]],
    *,
    lyric_text_by_voice: LyricTextByVoice,
    time_sig: str,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    policy = shared_dotted_system_reserve(
        rows,
        lyric_text_by_voice,
        time_sig=time_sig,
    )
    if policy is None:
        return profiles, reconciled_widths
    allocation = apply_measured_reserves(
        rows[0], reconciled_widths[0], profiles[0].terminal_width,
        policy.retentions, policy.additions, label="shared dotted",
    )
    base_denominator = _system_denominator(reconciled_widths, profiles)
    if abs(base_denominator - policy.expected_denominator) > GEOMETRY_EPSILON:
        raise ValueError(
            "shared dotted base denominator drift: "
            f"expected {policy.expected_denominator}, actual {base_denominator}"
        )
    denominator_row_index = next(
        (
            index
            for index, row in enumerate(rows)
            if row and source_event_key(row[0]) == policy.denominator_event_key
        ),
        None,
    )
    if denominator_row_index is None:
        raise ValueError("shared dotted denominator owner is absent")
    adjusted_profiles = list(profiles)
    adjusted_profiles[denominator_row_index] = replace(
        adjusted_profiles[denominator_row_index],
        denominator_adjustment=(
            adjusted_profiles[denominator_row_index].denominator_adjustment
            + policy.denominator_change
        ),
    )
    adjusted_widths = [allocation.interval_widths, *reconciled_widths[1:]]
    final_denominator = _system_denominator(adjusted_widths, adjusted_profiles)
    if abs(final_denominator - policy.final_denominator) > GEOMETRY_EPSILON:
        raise ValueError(
            "shared dotted final denominator is inconsistent: "
            f"expected {policy.final_denominator}, actual {final_denominator}"
        )
    return adjusted_profiles, adjusted_widths


def _system_denominator(
    rows: list[tuple[float, ...]], profiles: list[LegacyIntrinsicProfile]
) -> float:
    return max(
        sum((*widths, p.terminal_width, p.final_bar_width, p.denominator_adjustment))
        for widths, p in zip(rows, profiles, strict=True)
    )


__all__ = ["apply_shared_dotted_system_reserve"]

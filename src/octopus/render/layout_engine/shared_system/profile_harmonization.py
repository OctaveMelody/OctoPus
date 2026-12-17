"""Ordered authority selection and profile-width harmonization."""

from __future__ import annotations

from dataclasses import replace

from ...core.layout_types import PageMetrics
from ..intrinsic.builder import build_legacy_intrinsic_profile
from ..profile_widths import share_matching_measure_profile_widths
from ..profiles import LegacyIntrinsicProfile
from .models import SharedSystemAdmission, SharedSystemClassification
from .profile_building import SharedRawProfiles, build_shared_raw_profiles


def prepare_shared_profiles(
    admission: SharedSystemAdmission,
    classification: SharedSystemClassification,
    *,
    metrics: PageMetrics,
    left: float,
) -> tuple[SharedRawProfiles, list[LegacyIntrinsicProfile]]:
    rows = list(admission.rows)
    raw = build_shared_raw_profiles(admission, classification, metrics=metrics, left=left)
    profiles = list(raw.profiles)

    def compact(index: int) -> LegacyIntrinsicProfile:
        profile = build_legacy_intrinsic_profile(
            rows[index], metrics=metrics, left=left, lyric_text_by_event={}
        )
        widths = list(profile.interval_widths)
        reserve = sum(raw.profiles[index].interval_widths) - sum(widths)
        if widths and reserve > 0:
            widths[-1] += reserve
        return replace(profile, interval_widths=tuple(widths))

    mixed = None
    if admission.mixed_origin_four_voice_grid:
        mixed = next(i for i, row in enumerate(rows) if row[0].x != left)
        profiles[mixed] = mixed_profile = compact(mixed)
    profiles = share_matching_measure_profile_widths(rows, profiles)
    if mixed is not None:
        profiles[mixed] = mixed_profile
    return raw, profiles


__all__ = ["prepare_shared_profiles"]

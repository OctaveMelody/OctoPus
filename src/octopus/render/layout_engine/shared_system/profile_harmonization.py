"""Ordered authority selection and profile-width harmonization."""

from __future__ import annotations

from dataclasses import replace

from ...core.layout_types import LayoutEvent, PageMetrics
from ..intrinsic.builder import _has_single_cjk_lyric_anchor, build_legacy_intrinsic_profile
from ..profile_widths import rhythm_groups, share_matching_measure_profile_widths
from ..profiles import LegacyIntrinsicProfile
from ..rows.row_signatures import row_lyric_profiles
from .models import LyricTextByVoice, SharedSystemAdmission, SharedSystemClassification
from .profile_building import SharedRawProfiles, build_shared_raw_profiles


def prepare_shared_profiles(
    admission: SharedSystemAdmission,
    classification: SharedSystemClassification,
    *,
    metrics: PageMetrics,
    left: float,
) -> tuple[SharedRawProfiles, list[LegacyIntrinsicProfile], bool]:
    rows = list(admission.rows)
    raw = build_shared_raw_profiles(admission, classification, metrics=metrics, left=left)
    profiles = list(raw.profiles)
    lyrics = admission.lyric_text_by_voice

    def compact(index: int) -> LegacyIntrinsicProfile:
        profile = build_legacy_intrinsic_profile(
            rows[index], metrics=metrics, left=left, lyric_text_by_event={}
        )
        widths = list(profile.interval_widths)
        reserve = sum(raw.profiles[index].interval_widths) - sum(widths)
        if widths and reserve > 0:
            widths[-1] += reserve
        return replace(profile, interval_widths=tuple(widths))

    if classification.uses_alternating_cjk_four_voice_grid:
        for v, row in enumerate(rows):
            texts = row_lyric_profiles(row, lyrics.get(row[0].voice, {}))
            widths = list(profiles[v].interval_widths)
            for i in range(min(len(widths), len(row) - 1)):
                if _has_single_cjk_lyric_anchor(tuple(texts[i])):
                    widths[i] += metrics.lyric_size / 2.0
            profiles[v] = replace(profiles[v], interval_widths=tuple(widths))
    if classification.uses_multi_voice_heterogeneous_authority_grid:
        authority = classification.visible_lyric_rows.index(True)
        profiles[authority] = compact(authority)
    mixed = None
    if admission.mixed_origin_four_voice_grid:
        mixed = next(i for i, row in enumerate(rows) if row[0].x != left)
        profiles[mixed] = mixed_profile = compact(mixed)
    single_rhythm = False
    if raw.policy.uses_compact_four_voice_grid:
        profiles, single_rhythm = _harmonize_compact_rhythm_profiles(
            rows, profiles, lyric_text_by_voice=lyrics
        )
    profiles = share_matching_measure_profile_widths(rows, profiles)
    if mixed is not None:
        profiles[mixed] = mixed_profile
    if raw.policy.uses_parallel_two_voice_lyric_grid:
        _transfer_parallel_accidental_excess(rows, profiles, list(raw.profiles))
    return raw, profiles, single_rhythm


def _harmonize_compact_rhythm_profiles(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    *,
    lyric_text_by_voice: LyricTextByVoice,
) -> tuple[list[LegacyIntrinsicProfile], bool]:
    groups = rhythm_groups(rows)
    visible = [
        i
        for i, row in enumerate(rows)
        if any(map(any, row_lyric_profiles(row, lyric_text_by_voice.get(row[0].voice, {}))))
    ]
    if len(visible) == len(groups) == 1:
        widths = _single_lyric_accidental_widths(rows, profiles, visible[0])
        return [replace(p, interval_widths=widths, terminal_width=18.0) for p in profiles], True
    for group in groups:
        if len(group) < 2:
            continue
        if len(visible) == 1 and visible[0] in group:
            widths = profiles[visible[0]].interval_widths
        else:
            members = [profiles[v].interval_widths for v in group]
            widths = tuple(map(max, zip(*members, strict=True)))
        for v in group:
            profiles[v] = replace(profiles[v], interval_widths=widths)
    return profiles, False


def _single_lyric_accidental_widths(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    lyric_index: int,
) -> tuple[float, ...]:
    widths = list(profiles[lyric_index].interval_widths)
    suppressed: set[int] = set()
    leading: set[int] = set()
    trailing: set[int] = set()
    for v, row in enumerate(rows):
        for i, item in enumerate(row[:-1]):
            if item.event.accidental is None:
                continue
            if i:
                leading.add(i - 1)
            shift = (
                item.event.duration_slashes and i + 2 < len(row) and "(" in row[i + 1].event.code
            )
            position = i + int(bool(shift))
            if item.event.accidental == "$":
                if v == lyric_index and i + 2 < len(row):
                    widths[position] -= 3.6
                    suppressed.add(position)
            elif i:
                trailing.add(position)
    # Leading reserves can restore a suppressed width. Trailing reserves cannot.
    reserve_positions = leading | (trailing - suppressed)
    for position in reserve_positions:
        widths[position] = max(profile.interval_widths[position] for profile in profiles)
    return tuple(widths)


def _transfer_parallel_accidental_excess(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    raw_profiles: list[LegacyIntrinsicProfile],
) -> None:
    # The caller has already established two voices with identical rhythm signatures.
    for v, row in enumerate(rows):
        adjusted = list(profiles[v].interval_widths)
        sibling = rows[1 - v]
        for i, item in enumerate(row[:-2]):
            other = sibling[i].event
            if (
                item.event.accidental is None
                and other.accidental is not None
                and other.duration_slashes
                and i + 1 < len(adjusted)
            ):
                excess = adjusted[i] - raw_profiles[v].interval_widths[i]
                if excess > 0:
                    adjusted[i] -= excess
                    adjusted[i + 1] += excess
        profiles[v] = replace(profiles[v], interval_widths=tuple(adjusted))


__all__ = ["prepare_shared_profiles"]

"""Ordered intrinsic-profile and reserve mutations for syllabic rows."""

from __future__ import annotations

import unicodedata
from dataclasses import replace

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ...core.layout_widths import BZ_OVERLAY_CLEARANCE
from ..dotted import dotted_reserves as dotted
from ..dotted.dotted_classifiers import hidden_sentinel_dotted_terminal_reserve_indices
from ..dotted.dotted_policy_types import DottedSecondEndingRelease
from ..dotted.dotted_temporary_meter import (
    DottedTemporaryMeterReserve,
    dotted_temporary_meter_reserve,
)
from ..dotted.dotted_terminal_transfers import (
    dotted_lyric_terminal_release_indices,
    lyricless_dotted_terminal_transfer,
)
from ..hidden import hidden_pickup_reserves as pickup
from ..intrinsic.builder import build_legacy_intrinsic_profile
from ..keys import resolve_source_event_key_indices
from ..profiles import LegacyIntrinsicProfile
from ..reserves import interval_reserves as reserves
from ..reserves.compound_reserves import apply_compound_beat_boundary_reserves
from ..reserves.reserve_classifiers import subdivided_tie_followup_release_index
from ..rows.row_signatures import row_lyric_profiles
from ..streams import uses_compound_meter
from .models import SyllabicProfileState, SyllabicRowRequest


def build_syllabic_profile_state(request: SyllabicRowRequest) -> SyllabicProfileState:
    """Apply row reserves in order, keeping event indices for projection."""
    row, lyrics = request.row, request.lyric_text_by_event
    meter = request.metrics.time_sig
    leading = pickup.leading_first_ending_hidden_sentinel_release_index(row, lyrics, time_sig=meter)
    profile, compound, closers, half_beat_hook, tail_grid = _build_base_syllabic_profile(request)
    for index in sorted(request.bz_spill_placeholder_positions):
        excess = profile.interval_widths[index] - BZ_OVERLAY_CLEARANCE
        if excess > GEOMETRY_EPSILON:
            moved = reserves.transfer_interval_reserve_to_terminal(
                profile.interval_widths,
                interval_index=index,
                terminal_reserve=profile.terminal_width,
                transfer_width=excess,
            )
            profile = replace(
                profile,
                interval_widths=moved.interval_widths,
                terminal_width=moved.terminal_reserve,
            )

    ending = dotted.dotted_second_ending_release(row, lyrics, time_sig=meter)
    if ending is not None:
        profile = _apply_dotted_policy(row, profile, ending)
    profile = pickup.apply_hidden_pickup_reserves(row, lyrics, time_sig=meter, profile=profile)
    temporary = dotted_temporary_meter_reserve(row, lyrics, time_sig=meter)
    if temporary is not None:
        profile = _apply_dotted_policy(row, profile, temporary)
    profile = pickup.apply_decorated_prebar_reserves(row, time_sig=meter, profile=profile)

    widths, terminal = profile.interval_widths, profile.terminal_width
    tie = subdivided_tie_followup_release_index(row)
    if tie is not None and tie + 1 < len(widths):
        widths = reserves.release_interval_reserve_excess(
            widths, interval_index=tie, retained_width=widths[tie + 1]
        ).interval_widths
    sentinel = dotted.lyric_owned_hidden_sentinel_reserve_index(row, lyrics)
    if sentinel is not None:
        widths = reserves.add_interval_reserve(
            widths, interval_index=sentinel, added_width=9.0
        ).interval_widths
    for classify in (
        dotted.second_ending_dotted_lyric_reserve_indices,
        dotted.single_verse_cross_bar_dotted_reserve_indices,
    ):
        indices = classify(row, lyrics)
        if indices:
            widths = reserves.add_interval_reserves(
                widths, added_width_by_index=dict.fromkeys(indices, 9.0)
            ).interval_widths

    releases = dotted_lyric_terminal_release_indices(row, lyrics)
    if releases:
        allocation = reserves.allocate_interval_reserves_with_terminal_release(
            widths,
            added_width_by_index=dict.fromkeys(releases, 9.0),
            terminal_reserve=terminal,
            terminal_release=9.0,
        )
        widths, terminal = allocation.interval_widths, allocation.terminal_reserve
    transfer = lyricless_dotted_terminal_transfer(row, lyrics)
    if transfer is not None:
        owners = resolve_source_event_key_indices(row, transfer.reserve_event_keys)
        allocation = reserves.allocate_interval_reserves_with_terminal_release(
            widths,
            added_width_by_index=dict.fromkeys(owners, transfer.reserve_width),
            terminal_reserve=terminal,
            terminal_release=transfer.terminal_release,
        )
        widths, terminal = allocation.interval_widths, allocation.terminal_reserve
    entries = dotted.dotted_cross_row_entry_reserve_indices(row, lyrics)
    if entries:
        widths = reserves.add_interval_reserves(
            widths, added_width_by_index=dict.fromkeys(entries, 9.0)
        ).interval_widths
    correction = hidden_sentinel_dotted_terminal_reserve_indices(row, lyrics)
    if correction is not None:
        release, target, onset = resolve_source_event_key_indices(
            row, correction.reserve_event_keys
        )
        widths = reserves.allocate_dotted_onset_reserves(
            widths,
            retained_width_by_index={release: 18.0},
            added_width_by_index={target: 3.6, onset: 9.0},
            terminal_reserve=terminal,
            terminal_increase=0.0,
        ).interval_widths
    middle = dotted.dual_verse_middle_bar_reserve_index(row, lyrics)
    if middle is not None:
        widths = reserves.add_interval_reserve(
            widths, interval_index=middle, added_width=1.8
        ).interval_widths
    hook = dotted.lyric_deferred_hook_terminal_transfer_index(row, lyrics)
    if hook is not None:
        borrowed = reserves.transfer_terminal_reserve_to_interval(
            widths, interval_index=hook, terminal_reserve=terminal, transfer_width=9.0
        )
        widths, terminal = borrowed.interval_widths, borrowed.terminal_reserve

    profile = replace(profile, interval_widths=widths, terminal_width=terminal)
    return SyllabicProfileState(
        profile=profile,
        intrinsic_width=profile.denominator + request.intrinsic_width_adjustment,
        uses_compound_meter=compound,
        compound_tied_dotted_closers=tuple(closers),
        uses_compound_half_beat_spanning_hook=half_beat_hook,
        uses_leading_hook_dsb_tail_grid=tail_grid,
        subdivided_tie_release_index=tie,
        dual_verse_middle_bar_reserve_index=middle,
        dotted_lyric_terminal_release_indices=tuple(releases),
        leading_first_ending_sentinel_release_index=leading,
    )


def _apply_dotted_policy(
    row: list[LayoutEvent],
    profile: LegacyIntrinsicProfile,
    policy: DottedSecondEndingRelease | DottedTemporaryMeterReserve,
) -> LegacyIntrinsicProfile:
    if isinstance(policy, DottedTemporaryMeterReserve):
        label, additions = "temporary-meter dotted", policy.additions
    else:
        label, additions = "dotted second-ending", ()
    change = reserves.apply_measured_reserves(
        row,
        profile.interval_widths,
        profile.terminal_width,
        policy.retentions,
        additions,
        label=label,
    )
    if abs(change.denominator_change - policy.denominator_change) > GEOMETRY_EPSILON:
        if isinstance(policy, DottedSecondEndingRelease):
            raise ValueError("dotted second-ending runtime denominator delta is inconsistent")
        raise ValueError(f"{label} denominator delta is inconsistent")
    updated = replace(profile, interval_widths=change.interval_widths)
    expected = profile.denominator + change.denominator_change
    if abs(updated.denominator - expected) > GEOMETRY_EPSILON:
        raise ValueError(f"{label} final denominator is inconsistent")
    return updated


def _build_base_syllabic_profile(
    request: SyllabicRowRequest,
) -> tuple[LegacyIntrinsicProfile, bool, frozenset[int], bool, bool]:
    """Adjust lyric and hook widths before calculating compound-meter reserves."""
    row, metrics = request.row, request.metrics
    profile = build_legacy_intrinsic_profile(
        row, metrics=metrics, left=request.left, lyric_text_by_event=request.lyric_text_by_event
    )
    lyrics = row_lyric_profiles(row, request.lyric_text_by_event)
    widths = list(profile.interval_widths)
    if request.uses_numbered_cjk_verse_label:
        remaining = 20.0
        for index, texts in enumerate(lyrics[:-1]):
            if not remaining:
                break
            long_texts = [
                text
                for text in texts
                if sum(
                    unicodedata.east_asian_width(ch) in {"W", "F"}
                    for ch in text.rstrip("，。！？、；：,")
                )
                >= 2
            ]
            if long_texts:
                punctuated = any(text.endswith(tuple("，。！？、；：")) for text in long_texts)
                reserve = min(20.0 if punctuated else 10.0, remaining)
                widths[index] += reserve
                remaining -= reserve
        if widths and remaining < 20.0:
            widths[-1] -= 20.0 - remaining
    if request.terminal_cross_row_hook and widths:
        widths[-1] += 9.0
    if request.localizes_cross_row_hook_opener:
        for index, item in enumerate(row[:-1]):
            if "zkh" in item.event.decorations:
                if index < len(widths):
                    widths[index] += 9.0
                break
    profile = replace(profile, interval_widths=tuple(widths))

    compound = uses_compound_meter(metrics.time_sig)
    internal_meter = any("'p:" in item.event.code for item in row[1:-1])
    meter_led_hook = (
        "'p:" in row[0].event.code
        and any("zkh" in item.event.decorations for item in row[1:-1])
        and "ykh" in row[-2].event.decorations
        and not any(map(any, lyrics))
    )
    leading_hook = "zkh" in row[0].event.decorations and any(
        "ykh" in item.event.decorations for item in row[1:]
    )
    bar = MusicTokenKind.BARLINE
    half_beat_hook = (
        compound
        and leading_hook
        and sum(item.event.kind == bar for item in row) >= 4
        and all(item.event.kind == bar or item.event.duration_slashes == 1 for item in row)
    )
    if compound and (
        request.uses_lyricless_cross_row_compound_grid
        or internal_meter
        or meter_led_hook
        or half_beat_hook
    ):
        profile = apply_compound_beat_boundary_reserves(
            row,
            profile,
            borrows_following_reserve=internal_meter,
            keeps_pickup_reserve=len(row) > 1 and row[1].event.kind == bar,
        )

    widths = list(profile.interval_widths)
    notes = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
    closers = frozenset(
        index
        for index, item in enumerate(row[:-1])
        if compound
        and item.event.duration_dots
        and item.event.duration_slashes
        and ")" in item.event.code
        and "~" in item.event.code
        and row[index + 1].event.kind in notes
    )
    for index in closers:
        widths[index] += 9.0
    if request.reserves_lyric_dotted_notes:
        for index, item in enumerate(row[:-2]):
            event = item.event
            if (
                event.kind in notes
                and event.duration_dots
                and event.duration_slashes
                and lyrics[index]
            ):
                widths[index] += 9.0
    tail_grid = (
        leading_hook
        and any("&dsb_a" in item.event.code for item in row)
        and any(item.block == "dsb-tail" for item in row)
    )
    if tail_grid:
        anchor = next(i for i, item in enumerate(row) if "&dsb_a" in item.event.code)
        tied = next(
            i
            for i in range(anchor - 1, -1, -1)
            if "(" in row[i].event.code
            and row[i + 1].event.kind == MusicTokenKind.EXTENSION
            and ")" in row[i + 2].event.code
        )
        widths[tied] -= 18.0
        widths[tied + 1] -= 18.0
    return (
        replace(profile, interval_widths=tuple(widths)),
        compound,
        closers,
        half_beat_hook,
        tail_grid,
    )


__all__ = ["build_syllabic_profile_state"]

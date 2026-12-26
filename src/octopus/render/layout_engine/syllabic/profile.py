"""Ordered intrinsic-profile and reserve mutations for syllabic rows."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON
from ...core.layout_widths import BZ_OVERLAY_CLEARANCE, INTRINSIC_SHORT_STEP
from ...core.lyric_text import CJK_TRAILING_PUNCTUATION, wide_count
from ..dotted import dotted_reserves as dotted
from ..dotted.dotted_classifiers import hidden_sentinel_dotted_terminal_reserve_indices
from ..dotted.dotted_temporary_meter import dotted_temporary_meter_reserve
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
from ..signatures import measure_durations
from ..streams import first_meter, uses_compound_meter
from .models import SyllabicProfileState, SyllabicRowRequest


def build_syllabic_profile_state(request: SyllabicRowRequest) -> SyllabicProfileState:
    """Apply row reserves in order, keeping event indices for projection."""
    row, lyrics = request.row, request.lyric_text_by_event
    meter = request.metrics.time_sig
    profile, compound, closers, half_beat_hook, tail_grid = _build_base_syllabic_profile(request)
    for index in sorted(request.bz_spill_placeholder_positions):
        excess = profile.interval_widths[index] - BZ_OVERLAY_CLEARANCE
        if excess > GEOMETRY_EPSILON:
            profile = reserves.transfer_to_terminal(
                profile.interval_widths, profile.terminal_width, index, excess
            ).apply_to(profile)

    ending = dotted.dotted_second_ending_release(row, lyrics, time_sig=meter)
    if ending is not None:
        profile = reserves.apply_measured_reserves(
            row, profile, ending.retentions, label="dotted second-ending",
            expected_delta=ending.denominator_change,
        )
    profile = pickup.apply_hidden_pickup_reserves(row, lyrics, time_sig=meter, profile=profile)
    temporary = dotted_temporary_meter_reserve(row, lyrics, time_sig=meter)
    if temporary is not None:
        profile = reserves.apply_measured_reserves(
            row, profile, temporary.retentions, temporary.additions,
            label="temporary-meter dotted", expected_delta=temporary.denominator_change,
            # The same meter and cadence can have different lyric or accidental widths.
            skip_incompatible_widths=True,
        )
    profile = pickup.apply_decorated_prebar_reserves(row, time_sig=meter, profile=profile)

    widths, terminal = profile.interval_widths, profile.terminal_width
    tie = subdivided_tie_followup_release_index(row)
    if tie is not None and tie + 1 < len(widths):
        widths = reserves.cap_interval(widths, tie, widths[tie + 1]).interval_widths

    def add(indices: Iterable[int] | int | None, amount: float = 9.0, *,
            release: float = 0.0) -> None:
        nonlocal widths, terminal
        if indices is None:
            return
        additions = dict.fromkeys([indices] if isinstance(indices, int) else indices, amount)
        if additions:
            change = reserves.allocate(
                widths, terminal if release else 0.0, add=additions, release=release,
            )
            widths = change.interval_widths
            if release:
                terminal = change.terminal_reserve

    # Shared voices already own their onset columns. Never widen them locally.
    solo = not request.shared_voices and not request.bz_spill_placeholder_positions
    if solo and first_meter(meter) == (2, 4):
        add(dotted.lyric_owned_hidden_sentinel_reserve_index(row, lyrics))
    if (solo and first_meter(meter) == (4, 4) and any(i.event.duration_dots for i in row)
            and not any(i.block or "'p:" in i.event.code for i in row)):
        if row[-1].event.code == "|]/":
            add(dotted.second_ending_dotted_lyric_reserve_indices(row, lyrics))
        elif row[-1].event.code == "|" and measure_durations(row) == (4, 4, 4):
            transfer = lyricless_dotted_terminal_transfer(row, lyrics)
            if transfer is not None and terminal >= 18.0:
                add(resolve_source_event_key_indices(row, transfer), release=18.0)
            elif terminal >= 9.0 and (sung := dotted_lyric_terminal_release_indices(row, lyrics)):
                add(sung, release=9.0)
            elif terminal >= 9.0 and (
                hook := dotted.lyric_deferred_hook_terminal_transfer_index(row, lyrics)
            ) is not None:
                add(hook, release=9.0)
            else:
                add(dotted.single_verse_cross_bar_dotted_reserve_indices(row, lyrics))
                add(dotted.dotted_cross_row_entry_reserve_indices(row, lyrics))
    correction = hidden_sentinel_dotted_terminal_reserve_indices(row, lyrics)
    if correction is not None:
        release, target, onset = resolve_source_event_key_indices(row, correction)
        widths = reserves.allocate(
            widths, terminal, retain={release: INTRINSIC_SHORT_STEP}, add={target: 3.6, onset: 9.0},
        ).interval_widths
    add(dotted.dual_verse_middle_bar_reserve_index(row, lyrics), 1.8)

    profile = replace(profile, interval_widths=widths, terminal_width=terminal)
    return SyllabicProfileState(
        profile=profile,
        intrinsic_width=profile.denominator + request.intrinsic_width_adjustment,
        uses_compound_meter=compound,
        compound_tied_dotted_closers=tuple(closers),
        uses_compound_half_beat_spanning_hook=half_beat_hook,
        uses_leading_hook_dsb_tail_grid=tail_grid,
    )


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
                if wide_count(text.rstrip(CJK_TRAILING_PUNCTUATION + ",")) >= 2
            ]
            if long_texts:
                punctuated = any(
                    text.endswith(tuple(CJK_TRAILING_PUNCTUATION)) for text in long_texts
                )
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
    closers = set()
    for index, item in enumerate(row[:-1]):
        event = item.event
        if not event.duration_dots or not event.duration_slashes:
            continue
        if (
            compound and ")" in event.code and "~" in event.code
            and row[index + 1].event.kind in notes
        ):
            closers.add(index)
            widths[index] += 9.0
        if (
            request.reserves_lyric_dotted_notes and index < len(row) - 2
            and event.kind in notes and lyrics[index]
        ):
            widths[index] += 9.0
    tail_grid = (
        leading_hook
        and any("&dsb_a" in item.event.code for item in row)
        and any(item.block == "dsb-tail" for item in row)
    )
    if tail_grid:
        anchor = next(i for i, item in enumerate(row) if "&dsb_a" in item.event.code)
        # Only transfer width when the opening hook has a tied extension to borrow from.
        for i in range(min(anchor, len(row) - 2) - 1, -1, -1):
            if (
                "(" in row[i].event.code and row[i + 1].event.kind == MusicTokenKind.EXTENSION
                and ")" in row[i + 2].event.code
            ):
                widths[i] -= INTRINSIC_SHORT_STEP
                widths[i + 1] -= INTRINSIC_SHORT_STEP
                break
    return (
        replace(profile, interval_widths=tuple(widths)),
        compound,
        frozenset(closers),
        half_beat_hook,
        tail_grid,
    )


__all__ = ["build_syllabic_profile_state"]

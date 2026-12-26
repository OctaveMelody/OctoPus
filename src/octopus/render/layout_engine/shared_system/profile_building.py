"""Raw intrinsic-profile construction for admitted shared rows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent, PageMetrics
from ...core.layout_widths import (
    INTRINSIC_LONG_STEP,
    INTRINSIC_PLAIN_STEP,
    INTRINSIC_SHORT_STEP,
)
from ...core.lyric_text import is_wide
from ..grid.grid_classifiers import uses_shifted_voice_measure_grid
from ..grid.shared_grid_policies import uses_single_lyric_compound_grid
from ..hidden.hidden_streams import event_duration_fraction
from ..intrinsic.builder import build_legacy_intrinsic_profile
from ..intrinsic.terminal import has_fullwidth_trailing_punctuation
from ..profiles import LegacyIntrinsicProfile
from ..reserves.compound_reserves import apply_compound_beat_boundary_reserves
from ..rows.row_signatures import row_lyric_profiles
from ..streams import uses_compound_meter
from .models import SharedSystemAdmission, SharedSystemClassification

_ACCIDENTAL_RESERVE = 3.6


@dataclass(frozen=True)
class SharedRawProfilePolicy:
    row_count: int
    uses_five_measure_grid: bool
    uses_shifted_voice_grid: bool
    uses_compact_four_voice_grid: bool
    uses_parallel_two_voice_lyric_grid: bool
    uses_compound_aligned_two_voice_lyric_grid: bool
    uses_primary_compound_beat_grid: bool
    uses_primary_dual_verse_compound_grid: bool
    uses_directive_origin_grid: bool
    uses_mixed_note_origins: bool


@dataclass(frozen=True)
class SharedRawProfiles:
    profiles: tuple[LegacyIntrinsicProfile, ...]
    visible_indices: tuple[int, ...]
    punctuation_indices_by_row: tuple[frozenset[int], ...]
    terminal_punctuation_by_row: tuple[bool, ...]
    skip_indices_by_row: tuple[frozenset[int], ...]
    skip_connector_indices_by_row: tuple[frozenset[int], ...]
    policy: SharedRawProfilePolicy


def build_shared_raw_profiles(
    admission: SharedSystemAdmission,
    classification: SharedSystemClassification,
    *,
    metrics: PageMetrics,
    left: float,
) -> SharedRawProfiles:
    rows = list(admission.rows)
    lyrics = admission.lyric_text_by_voice
    # Compound dual verses can replace the admitted lyric map after classification.
    lyric_rows = [row_lyric_profiles(row, lyrics.get(row[0].voice, {})) for row in rows]
    visible = tuple(i for i, texts in enumerate(lyric_rows) if any(map(any, texts)))
    both_sing = len(rows) == len(visible) == 2
    policy = SharedRawProfilePolicy(
        row_count=len(rows),
        uses_five_measure_grid=len(rows) >= 4 and all(
            sum(item.event.kind == MusicTokenKind.BARLINE for item in row) >= 5
            and row[-1].event.code == "|" for row in rows
        ),
        uses_shifted_voice_grid=uses_shifted_voice_measure_grid(rows),
        uses_compact_four_voice_grid=len(rows) == 4 and left == 83.0,
        uses_parallel_two_voice_lyric_grid=(
            both_sing and classification.same_rhythm
        ),
        uses_compound_aligned_two_voice_lyric_grid=(
            len(rows) == 2 and uses_compound_meter(metrics.time_sig)
            and classification.durations_match
            and (both_sing or uses_single_lyric_compound_grid(
                rows, list(classification.visible_lyric_rows)
            ))
        ),
        uses_primary_compound_beat_grid=classification.uses_primary_compound_beat_grid,
        uses_primary_dual_verse_compound_grid=classification.uses_primary_dual_verse_compound_grid,
        uses_directive_origin_grid=classification.uses_directive_origin_grid,
        uses_mixed_note_origins=admission.uses_mixed_note_origins,
    )
    results = [
        _build_row_profile(row, admission, policy, metrics, left, lyric_rows[i], is_primary=i == 0)
        for i, row in enumerate(rows)
    ]
    return SharedRawProfiles(
        visible_indices=visible,
        profiles=tuple(r[0] for r in results),
        punctuation_indices_by_row=tuple(r[1] for r in results),
        terminal_punctuation_by_row=tuple(r[2] for r in results),
        skip_indices_by_row=tuple(r[3] for r in results),
        skip_connector_indices_by_row=tuple(r[4] for r in results),
        policy=policy,
    )


def _build_row_profile(
    row: list[LayoutEvent], admission: SharedSystemAdmission, policy: SharedRawProfilePolicy,
    metrics: PageMetrics, left: float, lyric_rows: tuple[Sequence[str], ...], *, is_primary: bool,
) -> tuple[LegacyIntrinsicProfile, frozenset[int], bool, frozenset[int], frozenset[int]]:
    voice = row[0].voice
    lyric_text_by_event = dict(admission.lyric_text_by_voice.get(voice, {}))
    lyric_gap_by_event = admission.lyric_gap_by_voice.get(voice, {})
    profile = build_legacy_intrinsic_profile(
        row,
        metrics=metrics,
        left=left,
        lyric_text_by_event=lyric_text_by_event,
        shares_barline_columns=policy.row_count > 1,
    )
    if policy.uses_primary_compound_beat_grid and is_primary:
        profile = apply_compound_beat_boundary_reserves(row, profile)
    interval_widths = list(profile.interval_widths)
    dual = policy.uses_primary_dual_verse_compound_grid
    compact = policy.uses_compact_four_voice_grid
    shifted = policy.uses_shifted_voice_grid
    compact_five = compact and policy.uses_five_measure_grid
    rests = {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
    _apply_accidentals(row, interval_widths, secondary_dual=dual and not is_primary)
    punctuation = tuple(map(has_fullwidth_trailing_punctuation, lyric_rows))
    blank = {i for i, texts in enumerate(lyric_rows) if texts and not any(texts)}
    punctuation_indices: set[int] = set()
    skip_connector_indices: set[int] = set()
    aligned_punctuation_transfer = 0.0
    dotted_grid = (
        compact or policy.row_count == 3 and left == 105.0 or policy.uses_directive_origin_grid
    )
    bar = MusicTokenKind.BARLINE
    extension = MusicTokenKind.EXTENSION
    sounded = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
    for i, width in enumerate(interval_widths):
        event, following = row[i].event, row[i + 1].event
        texts = lyric_rows[i]
        dotted = event.duration_dots and event.duration_slashes
        has_next = i + 1 < len(interval_widths)
        if dual and "~" in event.code:
            if (dotted and event.duration_slashes == 1 and following.duration_slashes == 2
                    and row[i + 2].event.kind == bar and width == INTRINSIC_SHORT_STEP):
                width += 9.0
                if aligned_punctuation_transfer >= 9.0:
                    aligned_punctuation_transfer -= 9.0
            if width > 40.0 and any(len(text) == 2 and all(map(is_wide, text)) for text in texts):
                width = 40.0
        if compact:
            comma = next((text for text in texts if text.endswith(",")), None)
            if comma is not None:
                width -= 12.0 if len(comma) <= 3 else 10.0
        if dotted_grid and texts and dotted and event.kind in sounded:
            if has_next and (punctuation[i] or i and ")" in event.code and punctuation[i - 1]):
                width += 3.6
                interval_widths[i + 1] += 3.6
            else:
                width += 9.0

        # Compact and shifted reserves follow the dotted adjustment, before punctuation.
        if (compact_five and event.kind in sounded
                and (following.kind in rests or following.kind == extension)
                and any(not text.isascii() for text in texts)
                and event_duration_fraction(event) == 1):
            width = max(width, 45.0 if following.kind == extension else 63.0)
        if i in blank and ")" in event.code:
            if compact_five:
                if following.kind in rests:
                    if policy.uses_mixed_note_origins:
                        width = INTRINSIC_LONG_STEP if event.duration_dots else INTRINSIC_PLAIN_STEP
                    else:
                        width = max(width, 45.0)
                if any(lyric_gap_by_event.get((e.event.span.start.line, e.event.index), 0) >= 3
                       for e in row[i + 1:i + 3]):
                    width = max(width, INTRINSIC_PLAIN_STEP)
            if i and (shifted or compact):
                previous = row[i - 1].event
                if shifted and following.kind == bar and "(" in previous.code:
                    width += INTRINSIC_SHORT_STEP
                if previous.kind == bar and (following.kind != extension
                        or sum(e.event.kind == bar for e in row[i + 1:]) >= 2):
                    width += 9.0
            if (event.code.endswith("//)") and "(//" in following.code
                    and event.octave == following.octave):
                skip_connector_indices.add(i)
        if punctuation[i]:
            if shifted and has_next and i + 1 in blank and row[i + 2].event.kind == bar:
                interval_widths[i + 1] += INTRINSIC_SHORT_STEP
                punctuation_indices.add(i + 1)
            if following.kind == bar:
                if dual:
                    aligned_punctuation_transfer += INTRINSIC_SHORT_STEP
                elif not (policy.uses_parallel_two_voice_lyric_grid
                          or policy.uses_compound_aligned_two_voice_lyric_grid):
                    width += INTRINSIC_SHORT_STEP
                    punctuation_indices.add(i)
        interval_widths[i] = width
    terminal = profile.terminal_width
    if punctuation[-2]:
        terminal = 18.0
    elif compact_five and row[-2].event.kind == extension and any(lyric_rows[-3]):
        terminal = 36.0
    profile = replace(
        profile,
        interval_widths=tuple(interval_widths),
        terminal_width=terminal,
        denominator_adjustment=profile.denominator_adjustment + aligned_punctuation_transfer,
    )
    return (
        profile,
        frozenset(punctuation_indices),
        punctuation[-2],
        frozenset(i for i in blank if i < len(interval_widths)),
        frozenset(skip_connector_indices),
    )


def _apply_accidentals(
    row: list[LayoutEvent], interval_widths: list[float], *, secondary_dual: bool
) -> None:
    # The terminal width is separate. Only transfer between existing intervals.
    for i in range(len(interval_widths) - 1):
        event, following = row[i].event, row[i + 1].event
        if event.accidental is None or event.duration_slashes != 1:
            continue
        if (secondary_dual and i + 2 < len(interval_widths) and following.duration_slashes == 1
                and "~" in event.code and "~" in following.code and following.duration_dots
                and row[i + 2].event.duration_slashes == 2
                and event.pitch == following.pitch == row[i + 2].event.pitch
                and row[i + 3].event.kind == MusicTokenKind.BARLINE):
            interval_widths[i + 2] += _ACCIDENTAL_RESERVE
        if (i and event.accidental == "#" and row[i - 1].event.pitch == following.pitch == 3
                and row[i - 1].event.duration_slashes == following.duration_slashes == 1):
            interval_widths[i] -= _ACCIDENTAL_RESERVE
            interval_widths[i + 1] += _ACCIDENTAL_RESERVE


__all__ = ["SharedRawProfilePolicy", "SharedRawProfiles", "build_shared_raw_profiles"]

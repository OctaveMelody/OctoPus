"""Raw intrinsic-profile construction for admitted shared rows."""

from __future__ import annotations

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
from ..reserves.compound_reserves import (
    apply_compound_beat_boundary_reserves,
)
from ..rows.row_signatures import (
    row_lyric_profiles,
)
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
    visible = tuple(
        i for i, row in enumerate(rows)
        if any(map(any, row_lyric_profiles(row, lyrics.get(row[0].voice, {}))))
    )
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
        _build_row_profile(row, admission, policy, metrics, left, is_primary=i == 0)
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
    metrics: PageMetrics, left: float, *, is_primary: bool,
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
    punctuation_indices: set[int] = set()
    skip_indices: set[int] = set()
    skip_connector_indices: set[int] = set()
    aligned_punctuation_transfer = 0.0
    lyric_rows = tuple(
        lyric_text_by_event.get((item.event.span.start.line, item.event.index), ()) for item in row
    )

    def apply_compact_and_shifted(
        index: int, texts: tuple[str, ...], next_texts: tuple[str, ...]
    ) -> None:
        event = row[index].event
        following = row[index + 1].event.kind
        if compact_five and any(texts):
            if (
                any(not ch.isascii() for text in texts for ch in text)
                and event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
                and event_duration_fraction(event) == 1
                and (following in rests or following == MusicTokenKind.EXTENSION)
            ):
                minimum = 45.0 if following == MusicTokenKind.EXTENSION else 63.0
                interval_widths[index] = max(interval_widths[index], minimum)
        if texts and not any(texts) and ")" in event.code:
            if compact_five:
                if following in rests:
                    if policy.uses_mixed_note_origins:
                        interval_widths[index] = (
                            INTRINSIC_LONG_STEP if event.duration_dots else INTRINSIC_PLAIN_STEP
                        )
                    else:
                        interval_widths[index] = max(interval_widths[index], 45.0)
                if any(
                    lyric_gap_by_event.get((later.event.span.start.line, later.event.index), 0) >= 3
                    for later in row[index + 1 : index + 3]
                ):
                    interval_widths[index] = max(interval_widths[index], INTRINSIC_PLAIN_STEP)
            if index > 0 and (shifted or compact):
                previous = row[index - 1].event
                if shifted and following == MusicTokenKind.BARLINE and "(" in previous.code:
                    interval_widths[index] += INTRINSIC_SHORT_STEP
                if previous.kind == MusicTokenKind.BARLINE and (
                    following != MusicTokenKind.EXTENSION
                    or sum(i.event.kind == MusicTokenKind.BARLINE for i in row[index + 1 :]) >= 2
                ):
                    interval_widths[index] += 9.0
        if (
            shifted
            and has_fullwidth_trailing_punctuation(texts)
            and next_texts
            and not any(next_texts)
            and index + 1 < len(interval_widths)
            and index + 2 < len(row)
            and row[index + 2].event.kind == MusicTokenKind.BARLINE
        ):
            interval_widths[index + 1] += INTRINSIC_SHORT_STEP
            punctuation_indices.add(index + 1)

    for index in range(len(interval_widths)):
        texts, next_texts = lyric_rows[index], lyric_rows[index + 1]
        previous_texts = lyric_rows[index - 1] if index else ()
        if (
            dual
            and row[index].event.duration_dots
            and row[index].event.duration_slashes == 1
            and "~" in row[index].event.code
            and row[index + 1].event.duration_slashes == 2
            and row[index + 2].event.kind == MusicTokenKind.BARLINE
            and interval_widths[index] == INTRINSIC_SHORT_STEP
        ):
            interval_widths[index] += 9.0
            if aligned_punctuation_transfer >= 9.0:
                aligned_punctuation_transfer -= 9.0
        if (
            dual
            and _has_two_cjk_extension_lyric(row[index].event.code, texts)
            and interval_widths[index] > 40.0
        ):
            interval_widths[index] = 40.0
        comma_text = next((text for text in texts if text.endswith(",")), None)
        if compact and comma_text is not None:
            interval_widths[index] -= 12.0 if len(comma_text.removesuffix(",")) < 3 else 10.0
        if texts and not any(texts):
            skip_indices.add(index)
        if (
            (
                compact
                or policy.row_count == 3 and left == 105.0
                or policy.uses_directive_origin_grid
            )
            and texts
            and row[index].event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
            and row[index].event.duration_dots
            and row[index].event.duration_slashes
        ):
            if (
                (
                    has_fullwidth_trailing_punctuation(texts)
                    or ")" in row[index].event.code
                    and has_fullwidth_trailing_punctuation(previous_texts)
                )
                and index + 1 < len(interval_widths)
            ):
                interval_widths[index] += 3.6
                interval_widths[index + 1] += 3.6
            else:
                interval_widths[index] += 9.0
        apply_compact_and_shifted(index, texts, next_texts)
        if row[index + 1].event.kind == MusicTokenKind.BARLINE and (
            has_fullwidth_trailing_punctuation(texts)
        ):
            if dual:
                aligned_punctuation_transfer += INTRINSIC_SHORT_STEP
            elif not (
                policy.uses_parallel_two_voice_lyric_grid
                or policy.uses_compound_aligned_two_voice_lyric_grid
            ):
                interval_widths[index] += INTRINSIC_SHORT_STEP
                punctuation_indices.add(index)
        if (
            texts
            and not any(texts)
            and row[index].event.code.endswith("//)")
            and "(//" in row[index + 1].event.code
            and row[index].event.octave == row[index + 1].event.octave
        ):
            skip_connector_indices.add(index)
    terminal_texts = lyric_rows[-2]
    profile = replace(
        profile,
        interval_widths=tuple(interval_widths),
        terminal_width=(
            18.0
            if has_fullwidth_trailing_punctuation(terminal_texts)
            else 36.0
            if compact_five
            and row[-2].event.kind == MusicTokenKind.EXTENSION
            and any(lyric_rows[-3])
            else profile.terminal_width
        ),
        denominator_adjustment=profile.denominator_adjustment + aligned_punctuation_transfer,
    )
    return (
        profile,
        frozenset(punctuation_indices),
        has_fullwidth_trailing_punctuation(terminal_texts),
        frozenset(skip_indices),
        frozenset(skip_connector_indices),
    )


def _apply_accidentals(
    row: list[LayoutEvent], interval_widths: list[float], *, secondary_dual: bool
) -> None:
    if secondary_dual:
        # A tied accidental keeps its reserve after the dotted continuation.
        for index, item in enumerate(row[:-3]):
            first, middle, last = item.event, row[index + 1].event, row[index + 2].event
            if (
                first.accidental is not None
                and first.duration_slashes == middle.duration_slashes == 1
                and "~" in first.code and "~" in middle.code and middle.duration_dots
                and last.duration_slashes == 2 and first.pitch == middle.pitch == last.pitch
                and row[index + 3].event.kind == MusicTokenKind.BARLINE
                and index + 2 < len(interval_widths)
            ):
                interval_widths[index + 2] += _ACCIDENTAL_RESERVE
    for index, item in enumerate(row[1:-2], start=1):
        if (
            item.event.accidental == "#"
            and item.event.duration_slashes == 1
            and row[index - 1].event.pitch == 3
            and row[index - 1].event.duration_slashes == 1
            and row[index + 1].event.pitch == 3
            and row[index + 1].event.duration_slashes == 1
        ):
            interval_widths[index] -= 3.6
            interval_widths[index + 1] += 3.6


def _has_two_cjk_extension_lyric(code: str, texts: tuple[str, ...]) -> bool:
    return "~" in code and any(
        len(text) == 2
        and all(is_wide(character) for character in text)
        for text in texts
    )


__all__ = ["SharedRawProfilePolicy", "SharedRawProfiles", "build_shared_raw_profiles"]

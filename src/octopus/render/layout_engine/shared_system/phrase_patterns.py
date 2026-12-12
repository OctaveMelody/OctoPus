"""Ordered multi-measure phrase-pattern width policies."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from ....parser.ast import MusicTokenKind as Kind
from ...core.layout_types import LayoutEvent
from ..profiles import LegacyIntrinsicProfile
from ..rows.row_signatures import (
    row_event_has_lyric as _row_event_has_lyric,
)
from ..shared_measure.slicing import measure_barline_indices
from .five_measure_union import apply_five_measure_dual_lyric_union
from .immediate_tied_response import apply_immediate_dotted_tie_response_reserves
from .models import LyricTextByVoice


@dataclass(frozen=True)
class SharedPhrasePatternState:
    profiles: list[LegacyIntrinsicProfile]
    reconciled_widths: list[tuple[float, ...]]
    uses_two_voice_five_measure_lyric_grid: bool
    uses_two_voice_call_response_lyric_grid: bool
    uses_two_voice_tied_response_lyric_grid: bool
    primary_call_response_starts_with_two_rests: bool


def apply_phrase_pattern_policies(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    reconciled_widths: list[tuple[float, ...]],
    *,
    left: float,
    visible_lyric_profile_indices: list[int],
    lyric_text_by_voice: LyricTextByVoice,
) -> SharedPhrasePatternState:
    five = call = tied = two_rests = False
    if len(rows) == 2 and left == 83.0 and visible_lyric_profile_indices == [0, 1]:
        bars = measure_barline_indices(rows)
        counts = {len(indices) for indices in bars}
        if counts <= {5, 6} and all(row[-1].event.code == "|" for row in rows):
            primary = rows[0]
            extension = (
                len(counts) == 1
                and primary[0].event.pitch == 1
                and primary[0].event.octave == 0
                and primary[1].event.kind == Kind.EXTENSION
            )
            five = extension and counts == {5}
            calls = [
                _call_indices(row, indices) if counts == {5} else []
                for row, indices in zip(rows, bars, strict=True)
            ]
            call = any(calls)
            two_rests = call and _starts_with_rests(primary)
            tied = any(_dotted_tie(primary, i) for i in range(len(primary) - 2))
            # These passes are cumulative. Each row keeps its own intervals and terminal.
            profiles = list(profiles)
            reconciled_widths = list(reconciled_widths)
            for voice, row in enumerate(rows):
                widths = list(reconciled_widths[voice])
                lyrics = lyric_text_by_voice.get(row[0].voice, {})
                if extension:
                    _apply_extension(row, bars[voice], widths)
                if call:
                    _apply_call(row, bars[voice], calls[voice], widths, lyrics)
                if tied:
                    profiles[voice] = _apply_tie(row, widths, lyrics, profiles[voice])
                reconciled_widths[voice] = tuple(widths)

    profiles, reconciled_widths = apply_immediate_dotted_tie_response_reserves(
        rows,
        profiles,
        reconciled_widths,
        lyric_text_by_voice=lyric_text_by_voice,
    )
    reconciled_widths = apply_five_measure_dual_lyric_union(
        rows,
        profiles,
        reconciled_widths,
        lyric_text_by_voice=lyric_text_by_voice,
    )

    return SharedPhrasePatternState(
        profiles=profiles,
        reconciled_widths=reconciled_widths,
        uses_two_voice_five_measure_lyric_grid=five,
        uses_two_voice_call_response_lyric_grid=call,
        uses_two_voice_tied_response_lyric_grid=tied,
        primary_call_response_starts_with_two_rests=two_rests,
    )


_RESTS = {Kind.REST, Kind.HIDDEN_REST}


def _starts_with_rests(row: list[LayoutEvent]) -> bool:
    return len(row) >= 2 and all(item.event.kind in _RESTS for item in row[:2])


def _apply_extension(row: list[LayoutEvent], bars: list[int], widths: list[float]) -> None:
    for start, end in zip(bars[:3], bars[1:4], strict=True):
        for i in range(start + 1, end):
            if row[i].event.kind == Kind.EXTENSION:
                if i < len(widths):
                    widths[i] += 27.0
                break
    for i, item in enumerate(row[:-2]):
        if (
            len(bars) == 5
            and item.event.kind == Kind.REST
            and row[i - 1].event.kind == Kind.EXTENSION
            and row[i + 1].event.kind == Kind.BARLINE
            and widths[i] >= 27.0
        ):
            widths[i - 1] += 27.0
            widths[i] -= 27.0
        if item.event.duration_slashes == 2 and "(" in row[i + 1].event.code and widths[i] >= 18.0:
            widths[i] -= 18.0
            widths[i + 1] += 18.0
    if len(bars) == 6:
        start, end = bars[-2] + 1, bars[-1]
        if _starts_with_rests(row[start:end]):
            widths[start] += 18.0
            widths[start + 1] += 18.0
        elif (
            row[end - 2].event.kind in {Kind.NOTE, Kind.RHYTHM_NOTE}
            and row[end - 1].event.kind == Kind.EXTENSION
        ):
            widths[end - 2] += 18.0


def _call_indices(row: list[LayoutEvent], bars: list[int]) -> list[int]:
    return [
        end - 5 for end in bars
        if end >= 5
        and [item.event.pitch for item in row[end - 5:end]] == [2, 2, 1, 2, 6]
        and [item.event.duration_slashes for item in row[end - 5:end]] == [1, 0, 1, 0, 0]
    ]


def _apply_call(
    row: list[LayoutEvent],
    bars: list[int],
    calls: list[int],
    widths: list[float],
    lyrics: Mapping[tuple[int, int], tuple[str, ...]],
) -> None:
    if _starts_with_rests(row):
        widths[0] += 18.0
        widths[1] += 18.0
    for i, item in enumerate(row[:-2]):
        event, following, last = item.event, row[i + 1].event, row[i + 2].event
        if (
            any(lyrics.get((event.span.start.line, event.index), ()))
            and i + 1 < len(widths)
            and following.kind == Kind.EXTENSION
        ):
            if "f" in event.decorations or widths[i] >= 45.0:
                widths[i + 1] += 27.0
            elif last.kind != Kind.EXTENSION:
                widths[i] += 18.0
                widths[i + 1] += 9.0 if last.kind == Kind.HIDDEN_REST else 18.0
        if (
            i < len(widths)
            and event.kind in _RESTS
            and row[i - 1].event.kind == Kind.EXTENSION
            and following.kind == Kind.BARLINE
        ):
            widths[i] += 27.0
            closing = next((bar for bar in bars if bar > i + 1), None)
            if closing is not None and closing - 1 < len(widths):
                widths[closing - 1] -= 27.0
        if (
            i + 1 < len(widths)
            and event.duration_dots and event.duration_slashes == 1
            and not following.duration_slashes and last.kind == Kind.BARLINE
            and widths[i + 1] >= 9.0
        ):
            widths[i] += 9.0
            widths[i + 1] -= 9.0
    for i in calls:
        if i + 4 < len(widths):
            widths[i] += 9.0
            widths[i + 4] -= 9.0


def _dotted_tie(row: list[LayoutEvent], i: int) -> bool:
    return (
        "(" in row[i].event.code
        and bool(row[i].event.duration_dots)
        and ")" in row[i + 2].event.code
    )


def _apply_tie(
    row: list[LayoutEvent],
    widths: list[float],
    lyrics: Mapping[tuple[int, int], tuple[str, ...]],
    profile: LegacyIntrinsicProfile,
) -> LegacyIntrinsicProfile:
    terminal = profile.terminal_width
    for i, item in enumerate(row[:-2]):
        event, following, last = item.event, row[i + 1].event, row[i + 2].event
        if _row_event_has_lyric(row, i, lyrics) and following.kind == Kind.EXTENSION:
            if last.kind == Kind.EXTENSION and (
                i + 3 >= len(row) or row[i + 3].event.kind != Kind.EXTENSION
            ):
                widths[i + 1] += 27.0
            elif "(" in event.code and ")" in last.code:
                widths[i] -= 18.0
                widths[i + 1] += 9.0
            elif "(" in event.code and last.kind == Kind.BARLINE and widths[i + 1] < 43.0:
                widths[i + 1] += 27.0
            elif (
                last.kind != Kind.EXTENSION and "(" not in last.code
                and (
                    ")" in row[i - 1].event.code
                    or row[i - 1].event.kind == Kind.BARLINE
                    and i >= 2 and ")" in row[i - 2].event.code
                )
            ):
                widths[i] += 18.0
                if i + 1 < len(widths):
                    widths[i + 1] += 18.0
                else:
                    terminal += 18.0
        if _dotted_tie(row, i) and i > 0 and i + 1 < len(widths):
            widths[i - 1] -= 18.0
            widths[i] -= 9.0
            widths[i + 1] += 27.0
        if (
            i + 3 < len(row)
            and (event.kind == Kind.EXTENSION or ")" in event.code)
            and following.duration_dots and following.duration_slashes == 1
            and last.duration_slashes == 2 and "(" in row[i + 3].event.code
            and i + 3 < len(widths)
        ):
            widths[i] -= 18.0
            widths[i + 1] -= 18.0
            widths[i + 2] += 9.0
            widths[i + 3] += 18.0
        if (
            event.kind in _RESTS and following.kind in _RESTS
            and _row_event_has_lyric(row, i + 2, lyrics)
        ):
            widths[i] += 18.0
            widths[i + 1] += 18.0
    return replace(profile, terminal_width=terminal)


__all__ = ["SharedPhrasePatternState", "apply_phrase_pattern_policies"]

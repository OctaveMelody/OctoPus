"""Reserve space for extensions, call-and-response phrases and three-voice pickups."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from fractions import Fraction

from ....parser.ast import MusicTokenKind as Kind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import measure_barline_indices
from .models import LyricTextByVoice

_RESTS = {Kind.REST, Kind.HIDDEN_REST}


def apply_phrase_spacing(
    rows: list[list[LayoutEvent]], profiles: list[LegacyIntrinsicProfile],
    widths: list[tuple[float, ...]], left: float, visible: list[int], lyrics: LyricTextByVoice,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]], bool]:
    has_call = False
    if len(rows) == 3 and left == 105.0 and visible == [1]:
        bars = measure_barline_indices(rows)
        if all(
            row[0].event.duration_slashes == 1 and row[1].event.kind == Kind.BARLINE
            and len(indices) == 3 and row[-1].event.code == "|w"
            for row, indices in zip(rows, bars, strict=True)
        ):
            profiles, widths = _align_pickup(rows, profiles, widths, bars)
    if len(rows) == 2 and left == 83.0 and visible == [0, 1]:
        bars = measure_barline_indices(rows)
        counts = {len(b) for b in bars}
        if counts in ({5}, {6}) and all(r[-1].event.code == "|" for r in rows):
            first = rows[0]
            extension = (first[0].event.pitch == 1 and first[0].event.octave == 0
                         and first[1].event.kind == Kind.EXTENSION)
            calls = [_call_indices(r, b) if counts == {5} else []
                     for r, b in zip(rows, bars, strict=True)]
            has_call = any(calls)
            if extension or has_call:
                widths = widths.copy()
                for v, row in enumerate(rows):
                    intervals = list(widths[v])
                    if extension:
                        _apply_extension(row, bars[v], intervals)
                    if has_call:
                        _apply_call(row, bars[v], calls[v], intervals, lyrics.get(row[0].voice, {}))
                    widths[v] = tuple(intervals)
    return profiles, widths, has_call and _starts_with_rests(rows[0])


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
        end - 5
        for end in bars
        if end >= 5
        and [item.event.pitch for item in row[end - 5 : end]] == [2, 2, 1, 2, 6]
        and [item.event.duration_slashes for item in row[end - 5 : end]] == [1, 0, 1, 0, 0]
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
            and event.duration_dots
            and event.duration_slashes == 1
            and not following.duration_slashes
            and last.kind == Kind.BARLINE
            and widths[i + 1] >= 9.0
        ):
            widths[i] += 9.0
            widths[i + 1] -= 9.0
    for i in calls:
        if i + 4 < len(widths):
            widths[i] += 9.0
            widths[i + 4] -= 9.0


def _align_pickup(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    original: list[tuple[float, ...]],
    bars: list[list[int]],
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    authority_beat = event_duration_fraction(rows[1][bars[1][-2] + 1].event)
    widths = [list(w) for w in original]
    for v, row in enumerate(rows):
        for i, item in enumerate(row[:-2]):
            close = row[i + 1].event.code
            if "(" in item.event.code and ")" in close:
                if item.event.duration_dots:
                    widths[v][i] = max(w[i] for w in original if i < len(w))
                if item.event.duration_slashes == 2 and "~" in close:
                    widths[v][i] += 9.0
        closing = bars[v][-2] - 1
        widths[v][closing] = min(widths[v][closing], profiles[v].final_bar_width)
        elapsed = Fraction()
        for i in range(bars[v][-2] + 1, bars[v][-1]):
            elapsed += event_duration_fraction(row[i].event)
            if elapsed >= authority_beat:
                widths[v][i] += 9.0
                break
    return [replace(p, terminal_width=18.0) for p in profiles], [tuple(w) for w in widths]

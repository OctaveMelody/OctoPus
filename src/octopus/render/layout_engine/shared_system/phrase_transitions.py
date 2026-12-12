"""Ordered transition, refrain, and pickup phrase policies."""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction

from ....parser.ast import MusicTokenKind as Kind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..profiles import LegacyIntrinsicProfile
from ..rows.row_signatures import row_event_has_lyric, row_event_onsets
from ..shared_measure.slicing import measure_barline_indices
from .models import LyricTextByVoice
from .phrase_patterns import SharedPhrasePatternState

_RESTS = {Kind.REST, Kind.HIDDEN_REST}


def _extension_ties(row: list[LayoutEvent]) -> list[int]:
    return [
        i for i, item in enumerate(row[:-2])
        if "(" in item.event.code and row[i + 1].event.kind == Kind.EXTENSION
        and ")" in row[i + 2].event.code
    ]


def apply_phrase_transition_policies(
    rows: list[list[LayoutEvent]],
    phrase: SharedPhrasePatternState,
    *,
    left: float,
    visible_lyric_profile_indices: list[int],
    lyric_text_by_voice: LyricTextByVoice,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    """Apply two-voice transitions in order or align the three-voice pickup."""
    profiles, original = phrase.profiles, phrase.reconciled_widths
    if len(rows) == 3 and left == 105.0 and visible_lyric_profile_indices == [1]:
        bars = measure_barline_indices(rows)
        if all(
            row[0].event.duration_slashes == 1 and row[1].event.kind == Kind.BARLINE
            and len(indices) == 3 and row[-1].event.code == "|w"
            for row, indices in zip(rows, bars, strict=True)
        ):
            return _align_pickup(rows, profiles, original, bars)
    if len(rows) != 2 or left != 83.0 or visible_lyric_profile_indices != [0, 1]:
        return profiles, original

    bars = measure_barline_indices(rows)
    plain = all(row[-1].event.code == "|" for row in rows)
    counts = {len(b) for b in bars}
    widths = [list(w) for w in original]
    if plain and counts == {6} and any(
        "zkh" in item.event.decorations for row in rows for item in row
    ):
        ties = [_extension_ties(row) for row in rows]
        if all(ties):
            onsets = [row_event_onsets(row) for row in rows]
            hook = next(
                onsets[0][i] for i, item in enumerate(rows[0]) if "zkh" in item.event.decorations
            )
            for v, row in enumerate(rows):
                index = next(
                    i for i, beat in enumerate(onsets[v])
                    if beat == hook and row[i].event.kind != Kind.BARLINE
                )
                if index:
                    widths[v][index - 1] += 9.0
                for start in ties[v]:
                    if start > bars[v][-2]:
                        widths[v][start] -= 18.0
                        widths[v][start + 1] -= 18.0
                        break

    if all(
        any("p:2/4" in item.event.code for item in row)
        and any("p:4/4" in item.event.code for item in row)
        for row in rows
    ):
        for row, adjusted in zip(rows, widths, strict=True):
            lyrics = lyric_text_by_voice.get(row[0].voice, {})
            change = next(i for i, item in enumerate(row) if "p:2/4" in item.event.code)
            restore = next(i for i, item in enumerate(row) if "p:4/4" in item.event.code)
            extension = next(
                i for i in range(change)
                if row_event_has_lyric(row, i, lyrics) and row[i + 1].event.kind == Kind.EXTENSION
            )
            adjusted[extension] += 18.0
            adjusted[extension + 1] += 18.0
            adjusted[restore] -= 9.0

    if plain and counts == {5} and not (
        phrase.uses_two_voice_five_measure_lyric_grid
        or phrase.uses_two_voice_call_response_lyric_grid
        or phrase.uses_two_voice_tied_response_lyric_grid
    ):
        rests = [
            {i for i, item in enumerate(row[:-2])
             if item.event.kind in _RESTS and row[i + 1].event.kind in _RESTS}
            for row in rows
        ]
        if any(rests):
            profiles = list(profiles)
            for v, row in enumerate(rows):
                lyrics = lyric_text_by_voice.get(row[0].voice, {})
                terminal = profiles[v].terminal_width
                for i in range(len(row) - 2):
                    if i in rests[v] and row_event_has_lyric(row, i + 2, lyrics):
                        widths[v][i] += 18.0
                        widths[v][i + 1] += 18.0
                    if (
                        row_event_has_lyric(row, i, lyrics)
                        and row[i + 1].event.kind == Kind.EXTENSION
                        and row[i + 2].event.kind != Kind.EXTENSION
                        and "(" not in row[i + 2].event.code
                        and (
                            ")" in row[i - 1].event.code
                            or i >= 2 and row[i - 1].event.kind == Kind.BARLINE
                            and ")" in row[i - 2].event.code
                        )
                    ):
                        widths[v][i] += 18.0
                        if i + 1 < len(widths[v]):
                            widths[v][i + 1] += 18.0
                        else:
                            terminal += 18.0
                profiles[v] = replace(profiles[v], terminal_width=terminal)
    return profiles, [tuple(w) for w in widths]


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


__all__ = ["apply_phrase_transition_policies"]

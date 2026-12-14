"""Union and response reserves for five-measure lyric rows."""

from __future__ import annotations

from dataclasses import replace
from math import fsum

from ....parser.ast import MusicTokenKind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..grid.union_grid import project_union_duration_grid
from ..profiles import LegacyIntrinsicProfile
from ..reserves.interval_reserves import add_interval_reserve, transfer_interval_reserve_to_terminal
from ..rows.row_signatures import row_event_onsets
from .models import LyricTextByVoice


def apply_five_measure_lyrics(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    widths: list[tuple[float, ...]],
    lyrics: LyricTextByVoice,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    """Five plain measures with a lyric map per voice. Density selects the reserve owner."""
    if len(rows) != 2 or not all(
        lyrics.get(row[0].voice)
        and row[-1].event.code == "|"
        and sum(i.event.kind == MusicTokenKind.BARLINE for i in row) == 5
        for row in rows
    ):
        return profiles, widths
    primary, secondary = rows
    if len(primary) != len(secondary):
        patterns = [_response_pattern_indices(row) for row in rows]
        if not all(len(found) == 1 for found in patterns):
            return profiles, widths
        profiles, widths = profiles.copy(), widths.copy()
        for v, (row, original) in enumerate(zip(rows, widths, strict=True)):
            widths[v] = add_interval_reserve(
                original, interval_index=patterns[v][0] + 2, added_width=9.0
            ).interval_widths
            if _has_extension_led_terminal_slur(row):
                moved = transfer_interval_reserve_to_terminal(
                    widths[v],
                    interval_index=len(row) - 3,
                    terminal_reserve=profiles[v].terminal_width,
                    transfer_width=18.0,
                )
                widths[v] = moved.interval_widths
                profiles[v] = replace(profiles[v], terminal_width=moved.terminal_reserve)
        return profiles, widths

    primary_indices = _primary_dotted_prebar_indices(primary)
    if len(primary_indices) != 2 or not secondary[0].event.code.endswith("("):
        return profiles, widths
    pickups = _secondary_prebar_rest_pickup_indices(secondary)
    onsets = row_event_onsets(primary)
    targets = {onsets[i] for i in primary_indices}
    matches = [
        i
        for i, beat in enumerate(row_event_onsets(secondary))
        if beat in targets and secondary[i].event.kind != MusicTokenKind.BARLINE
    ]
    if (
        len(matches) != 2
        or len(pickups) != 1
        or secondary[1].event.kind != MusicTokenKind.EXTENSION
    ):
        return profiles, widths
    union = project_union_duration_grid(rows, profiles, widths)
    projected = [list(w) for w in union]
    for i in primary_indices:
        projected[0][i - 1] += 18.0
        projected[0][i] -= 27.0
    for i in matches:
        projected[1][i - 1] -= 9.0
    pickup = pickups[0]
    projected[1][pickup] -= 18.0
    projected[1][pickup + 1] += 18.0
    if any(
        abs(fsum(before) - fsum(after) - 18.0) > GEOMETRY_EPSILON
        for before, after in zip(union, projected, strict=True)
    ):
        return profiles, widths
    # A reserve must not collapse or reverse a positive interval.
    for before, after in zip(union, projected, strict=True):
        if any(a <= 0 < b for b, a in zip(before, after, strict=True)):
            return profiles, union
    return profiles, [tuple(w) for w in projected]


def _primary_dotted_prebar_indices(row: list[LayoutEvent]) -> list[int]:
    return [
        index
        for index in range(1, len(row) - 1)
        if row[index - 1].event.duration_slashes == 1
        and row[index].event.duration_dots == 1
        and row[index].event.duration_slashes == 0
        and row[index + 1].event.kind == MusicTokenKind.BARLINE
    ]


def _secondary_prebar_rest_pickup_indices(row: list[LayoutEvent]) -> list[int]:
    return [
        index
        for index in range(len(row) - 2)
        if row[index].event.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
        and row[index].event.duration_slashes == 1
        and row[index + 1].event.duration_slashes == 1
        and row[index + 2].event.kind == MusicTokenKind.BARLINE
    ]


def _response_pattern_indices(row: list[LayoutEvent]) -> list[int]:
    return [
        index
        for index in range(len(row) - 3)
        if "(" in row[index].event.code
        and row[index].event.duration_dots == 1
        and row[index].event.duration_slashes == 0
        and ")" in row[index + 1].event.code
        and row[index + 2].event.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
        and row[index + 2].event.duration_slashes == 1
        and "(" in row[index + 3].event.code
        and row[index + 3].event.duration_slashes == 2
    ]


def _has_extension_led_terminal_slur(row: list[LayoutEvent]) -> bool:
    return (
        row[-4].event.kind == MusicTokenKind.EXTENSION
        and "(" in row[-3].event.code
        and row[-3].event.duration_slashes == 1
        and ")" in row[-2].event.code
        and row[-2].event.duration_slashes == 1
    )


__all__ = ["apply_five_measure_lyrics"]

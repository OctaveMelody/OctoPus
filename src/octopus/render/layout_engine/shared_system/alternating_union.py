"""Duration-union policy for alternating lyric/rhythm four-voice systems."""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..grid.union_grid import project_union_duration_grid
from ..profiles import LegacyIntrinsicProfile
from ..rows.row_signatures import row_event_onsets, shared_measure_durations_match
from ..streams import first_meter


def apply_alternating_four_voice_policies(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    reconciled_widths: list[tuple[float, ...]],
    *,
    visible_lyric_rows: list[bool],
    time_sig: str,
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    """Both 2/4 families align by beat, distinguishing bars from notes at the same onset."""
    if (
        len(rows) != 4
        or visible_lyric_rows != [True, False, True, False]
        or first_meter(time_sig) != (2, 4)
        or not shared_measure_durations_match(rows)
    ):
        return profiles, reconciled_widths
    bar = MusicTokenKind.BARLINE
    counts = {sum(i.event.kind == bar for i in row) for row in rows}
    if counts not in ({8}, {9}):
        return profiles, reconciled_widths

    # Keep the first matching event, even for zero-duration markers.
    notes: list[dict[Fraction | int, int]] = []
    bars: list[dict[Fraction | int, int]] = []
    for row in rows:
        notes.append({})
        bars.append({})
        for i, beat in enumerate(row_event_onsets(row)):
            target = bars if row[i].event.kind == bar else notes
            target[-1].setdefault(beat, i)

    if counts == {8}:
        tie, last = Fraction(11, 2), Fraction(31, 2)
        if (
            len(set(map(len, rows))) == 1
            or any(row[0].event.kind == bar for row in rows)
            or any(8 not in b or 14 not in b for b in bars)
            or any(
                tie not in notes[v] or not rows[v][notes[v][tie]].event.code.endswith("/)")
                for v in (2, 3)
            )
            or last not in notes[3]
            or not rows[3][notes[3][last]].event.code.endswith("/)")
        ):
            return profiles, reconciled_widths
        union = project_union_duration_grid(rows, profiles, reconciled_widths)
        projected = [list(w) for w in union]
        for v, widths in enumerate(projected):
            widths[bars[v][8] - 1] += 3.6
            widths[bars[v][14] - 1] -= 18.0
            if v >= 2:
                end = notes[v][tie]
                widths[end - 1] -= 18.0
                widths[end] += 18.0
        projected[3][notes[3][last] - 1] -= 18.0
        profiles = [
            replace(p, denominator_adjustment=p.denominator_adjustment + 10.8) for p in profiles
        ]
    else:
        if (
            9 not in notes[0]
            or "(" not in rows[0][notes[0][9]].event.code
            or any(
                9 not in notes[v] or rows[v][notes[v][9]].event.kind != MusicTokenKind.EXTENSION
                for v in (2, 3)
            )
            or 14 not in notes[3]
            or not rows[3][notes[3][14]].event.code.endswith("(")
        ):
            return profiles, reconciled_widths
        projected = [list(w) for w in reconciled_widths]

        def required(v: int, beat: int, *, barline: bool = False) -> int:
            index = (bars if barline else notes)[v]
            if beat not in index:
                kind = "barline" if barline else "event"
                raise ValueError(f"row has no {kind} at onset {beat}")
            return index[beat]

        slur = notes[0][9]
        closing = required(0, 14, barline=True)
        _apply_cursor_targets(projected[0], {closing: -4, closing + 1: 0})
        _apply_cursor_targets(projected[0], {slur: 5, slur + 1: 0})
        for v in (2, 3):
            entry = required(v, 8)
            middle, note = required(v, 10, barline=True), required(v, 10)
            targets = {entry: 1, entry + 1: -3}
            if v == 2:
                closing = required(v, 14, barline=True)
                targets.update({middle: 1, note: 5, note + 1: 0})
            else:
                targets.update({middle: 2, note: 1, note + 1: 5, note + 2: 0})
            _apply_cursor_targets(projected[v], targets)
            if v == 2:
                _apply_cursor_targets(projected[v], {closing: -4, closing + 1: 0})
        closing = notes[3][14]
        _apply_cursor_targets(projected[3], {closing: 4, closing + 1: 0})
    return profiles, [tuple(w) for w in projected]


def _apply_cursor_targets(widths: list[float], targets: dict[int, int]) -> None:
    previous_units = 0
    for index, units in sorted(targets.items()):
        widths[index - 1] += (units - previous_units) * 3.6
        previous_units = units


__all__ = ["apply_alternating_four_voice_policies"]

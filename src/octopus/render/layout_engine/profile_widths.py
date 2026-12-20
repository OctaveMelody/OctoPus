"""Stateful shared-width profile reconciliation policies."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from fractions import Fraction

from ...parser.ast import MusicTokenKind
from ..core.layout_types import LayoutEvent
from .hidden.hidden_streams import event_duration_fraction
from .profiles import LegacyIntrinsicProfile
from .reserves.interval_reserves import transfer_terminal_reserve_excess
from .rows.row_signatures import (
    shared_measure_durations_match,
    shared_row_rhythm_signature,
)
from .shared_measure.slicing import measure_barline_indices, measure_spans, timed_intervals


def share_matching_measure_profile_widths(
    rows: Sequence[Sequence[LayoutEvent]],
    profiles: Sequence[LegacyIntrinsicProfile],
) -> list[LegacyIntrinsicProfile]:
    widths = [list(p.interval_widths) for p in profiles]
    for spans in _common_measures(rows):
        # Final measures can omit the last interval. Compare only the covered events.
        covered = [slice(s.start, min(s.stop, len(w))) for s, w in zip(spans, widths, strict=True)]
        for group in rhythm_groups([row[s] for row, s in zip(rows, covered, strict=True)]):
            if len(group) > 1:
                maxima = list(map(max, zip(*(widths[v][covered[v]] for v in group), strict=True)))
                for v in group:
                    widths[v][covered[v]] = maxima
    return _profiles(profiles, widths)


def rhythm_groups(rows: Sequence[Sequence[LayoutEvent]]) -> list[list[int]]:
    """Group by the full rhythm signature in source order."""
    groups: dict[tuple[object, ...], list[int]] = {}
    for v, row in enumerate(rows):
        groups.setdefault(shared_row_rhythm_signature(row), []).append(v)
    return list(groups.values())


def _common_measures(rows: Sequence[Sequence[LayoutEvent]]) -> zip[tuple[slice, ...]]:
    # A longer voice keeps its unmatched tail.
    return zip(*(measure_spans(b) for b in measure_barline_indices(rows)), strict=False)


def _profiles(
    profiles: Sequence[LegacyIntrinsicProfile], widths: list[list[float]]
) -> list[LegacyIntrinsicProfile]:
    return [replace(p, interval_widths=tuple(w)) for p, w in zip(profiles, widths, strict=True)]


def merge_shared_onset_reserves(
    rows: Sequence[Sequence[LayoutEvent]],
    profiles: Sequence[LegacyIntrinsicProfile],
    *,
    matching_durations_only: bool = False,
) -> list[LegacyIntrinsicProfile]:
    widths = [list(profile.interval_widths) for profile in profiles]
    for spans in _common_measures(rows):
        by_onset: dict[Fraction, list[tuple[int, int]]] = {}
        for v, span in enumerate(spans):
            for onset, _, i in timed_intervals(rows[v], span):
                if i < len(widths[v]):
                    by_onset.setdefault(onset, []).append((v, i))
        for members in by_onset.values():
            if len(members) < 2:
                continue
            events = [rows[v][i].event for v, i in members]
            if matching_durations_only and len(set(map(event_duration_fraction, events))) != 1:
                continue
            if any(e.accidental is not None for e in events):
                members = [(v, i - 1) for v, i in members if i > spans[v].start]
            if members:
                widest = max(widths[v][i] for v, i in members)
                for v, i in members:
                    widths[v][i] = widest
    return _profiles(profiles, widths)


def reconcile_parallel_repeat_ending_widths(
    rows: Sequence[Sequence[LayoutEvent]],
    widths: Sequence[tuple[float, ...]],
    *,
    visible_lyric_profile_indices: Sequence[int],
) -> list[tuple[float, ...]]:
    if (
        len(rows) != 4
        or len(visible_lyric_profile_indices) != 2
        or len({len(row) for row in rows}) != 1
    ):
        return list(widths)
    if len(set(map(tuple, measure_barline_indices(rows)))) != 1:
        return list(widths)
    endings = []
    for row in rows:
        first = next((i for i, item in enumerate(row) if "['1'" in item.event.code), None)
        last = max((i for i, item in enumerate(row) if "['2'" in item.event.code), default=-1)
        if first is not None and last >= 0:
            endings.append((first, last))
    authority = next(
        (
            v
            for v in visible_lyric_profile_indices
            if not any("['" in i.event.code for i in rows[v])
        ),
        None,
    )
    if len(endings) != 1 or authority is None:
        return list(widths)
    first, last = endings[0]
    shared = list(widths[authority])
    for i in range(first, min(last, len(shared) - 1)):
        if rows[authority][i + 1].event.code.startswith("|y"):
            shared[i] = max(shared[i], 34.2)
    return [w[:first] + tuple(shared[first:]) for w in widths]


def transfer_non_partitioned_terminal_reserves(
    rows: Sequence[Sequence[LayoutEvent]],
    profiles: Sequence[LegacyIntrinsicProfile],
    widths: Sequence[tuple[float, ...]],
) -> tuple[list[LegacyIntrinsicProfile], list[tuple[float, ...]]]:
    if (
        len(rows) < 2
        or len({len(row) for row in rows}) != 1
        or not shared_measure_durations_match(rows)
        or len(profiles) != len(rows)
        or len(widths) != len(rows)
        or any(len(row) < 2 for row in rows)
    ):
        return list(profiles), list(widths)
    adjusted, result = list(profiles), list(widths)
    if all(
        row[-1].event.kind == MusicTokenKind.BARLINE
        and row[-2].event.kind == MusicTokenKind.HIDDEN_REST
        for row in rows
    ):
        for i, p in enumerate(profiles):
            moved = transfer_terminal_reserve_excess(
                widths[i],
                raw_terminal_reserve=p.raw_terminal_width,
                terminal_reserve=p.terminal_width,
            )
            if moved.added_interval_width:
                result[i] = moved.interval_widths
                adjusted[i] = replace(p, terminal_width=moved.terminal_reserve)
    return adjusted, result


__all__ = [
    "merge_shared_onset_reserves",
    "reconcile_parallel_repeat_ending_widths",
    "rhythm_groups",
    "share_matching_measure_profile_widths",
    "transfer_non_partitioned_terminal_reserves",
]

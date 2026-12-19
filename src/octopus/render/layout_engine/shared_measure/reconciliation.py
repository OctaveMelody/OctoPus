"""Per-voice shared-measure width replacement policy."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction
from math import isfinite

from ....parser.ast import MusicTokenKind as Kind
from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..beat_grid_engine.analysis import singleton_exact_beat_columns
from ..duration_partition import partition_shared_measure_widths_by_duration
from ..hidden.hidden_streams import event_duration_fraction
from ..profiles import LegacyIntrinsicProfile
from ..width_partition import partition_shared_measure_widths
from .policies import (
    allocate_shared_measure_deficit,
    find_punctuation_reserve,
    release_partial_boundary_reserves,
    transfer_terminal_cap_excess,
)
from .slicing import (
    iter_shared_measure_slices,
    measure_barline_indices,
    select_target_measure_index,
)

_NOTE = Kind.NOTE
_HELD_NOTE = (_NOTE, Kind.EXTENSION, Kind.EXTENSION)
_HELD_REST = (*_HELD_NOTE, Kind.REST)


def reconcile_shared_measure_widths(
    rows: list[list[LayoutEvent]],
    profiles: list[LegacyIntrinsicProfile],
    *,
    punctuation_indices_by_row: list[frozenset[int]] | None = None,
    terminal_punctuation_by_row: list[bool] | None = None,
    skip_indices_by_row: list[frozenset[int]] | None = None,
    skip_connector_indices_by_row: list[frozenset[int]] | None = None,
    uses_shifted_voice_grid: bool = False,
    uses_compact_four_voice_grid: bool = False,
    allows_partial_boundaries: bool = False,
    allows_shorter_measure_projection: bool = False,
) -> list[tuple[float, ...]]:
    for row in rows:
        for item in row:
            item.shared_beat_column = None
    widths = [list(profile.interval_widths) for profile in profiles]
    bar_indices = measure_barline_indices(rows)
    if not bar_indices or len({len(indices) for indices in bar_indices}) != 1:
        return [tuple(items) for items in widths]
    empty: list[frozenset[int]] = [frozenset()] * len(rows)
    punctuation = punctuation_indices_by_row or empty
    terminal = terminal_punctuation_by_row or [False] * len(rows)
    skipped = skip_indices_by_row or empty
    connectors = skip_connector_indices_by_row or empty
    shifted, compact = uses_shifted_voice_grid, uses_compact_four_voice_grid
    dedicated = shifted or compact or allows_partial_boundaries or allows_shorter_measure_projection
    if len(rows) == len(profiles) == 2 and not dedicated:
        _merge_compatible_singleton_onset_widths(
            rows, widths, bar_indices,
            terminal_punctuation_by_row=terminal,
            skip_connector_indices_by_row=connectors,
        )
    for ordinal, slices in enumerate(iter_shared_measure_slices(bar_indices)):
        owner = select_target_measure_index(slices, widths)
        span = slices[owner]
        punct, reserve = find_punctuation_reserve(slices, owner, punctuation, connectors)
        if reserve is not None:
            widths[owner][reserve] += 18.0
        target = widths[owner][span]
        total = sum(target)
        source_row = rows[owner][span]
        first = int(source_row[0].event.kind == Kind.BARLINE) if source_row else 0
        content = source_row[first:]
        source = [item.event for item in content]
        dotted = bool(source and source[0].duration_dots)
        final = ordinal == len(bar_indices[0]) - 1
        for v, part in enumerate(slices):
            original = widths[v][part]
            deficit = total - sum(original)
            if v == owner or deficit <= GEOMETRY_EPSILON or not original:
                continue
            current = rows[v][part]
            lead = int(current[0].event.kind == Kind.BARLINE)
            events = [item.event for item in current[lead:]]
            kinds = tuple(e.kind for e in events)
            rests = bool(events) and all(k in {Kind.REST, Kind.HIDDEN_REST} for k in kinds)
            extra = len(target) - len(original)
            result = list(original)
            if final and terminal[v]:
                pass
            elif (
                punct is not None and events and events[0].duration_dots
                and all(i in skipped[v] for i in range(part.start + lead + 1, part.stop))
            ):
                result[lead] += deficit
            elif (
                events and len(source) >= 2 and part.stop - 1 in punctuation[v]
                and "(" in events[0].code and events[0].pitch == source[0].pitch
                and not events[0].duration_dots and dotted
            ):
                addition = target[first] - result[lead]
                result[lead] += addition
                result[-1] += deficit - addition
            elif (
                shifted and len(events) == len(source) + 1 and dotted
                and span.stop - 1 in punctuation[owner]
            ) or (
                (shifted or compact) and extra == 0 and len(source) >= 2 and events
                and source[-1].code.endswith(")") and "(" in source[-2].code
                and span.stop - 1 in skipped[owner]
            ):
                result[lead] += deficit
            elif extra == 0 and (
                dotted and (rests or len(events) > 1 and kinds[1] == Kind.EXTENSION
                            or shifted and source[-1].kind == Kind.HIDDEN_REST)
                or [e.accidental for e in source if e.accidental is not None] == ["$", "="]
            ):
                result = list(target)
            elif len(events) == 2 and events[0].duration_dots and len(source) >= 4:
                # Preserve the incoming bar and omit any absent final interval.
                split = lead + 2
                result = [*target[:lead], sum(target[lead:split]), sum(target[split:])]
                result = result[:len(original)]
            elif final and extra == 1 and (
                rests and len(source) >= 2 and all(e.duration_slashes for e in source[-2:])
                or kinds == (*_HELD_REST, Kind.HIDDEN_REST)
            ):
                result = list(target[:-1])
            elif extra == 1 and kinds == _HELD_REST and (
                tuple(e.kind for e in source) == (*_HELD_NOTE, _NOTE, _NOTE)
            ):
                pass
            elif (
                extra == 1 and len(events) == 3 and len(source) >= 3
                and all("(" in pair[0].code and ")" in pair[1].code for pair in (events, source))
                and not any(c in events[2].code for c in "()")
                and all(e.duration_slashes for e in events[:2])
            ):
                # The bare note after the short pair shares the second group column.
                split = lead + 2
                result = [*target[:split], total - sum(target[:split])][:len(original)]
            elif extra > 0:
                result = partition_shared_measure_widths_by_duration(
                    target, original, source_row, current,
                    allow_partial_boundaries=compact or allows_partial_boundaries,
                    allow_shorter_current=allows_shorter_measure_projection,
                ) or partition_shared_measure_widths(target, original)
            else:
                result = allocate_shared_measure_deficit(original, deficit)
            result = transfer_terminal_cap_excess(
                result, current[lead:], content, raw_terminal_width=profiles[v].raw_terminal_width
            )
            if allows_partial_boundaries:
                result = release_partial_boundary_reserves(
                    result, rows[v], start=part.start, end=part.stop
                )
            widths[v][part] = result
    return [tuple(items) for items in widths]


_MIXED_ENTRIES = {"|", "|w", "|y"}


def _merge_compatible_singleton_onset_widths(
    rows: list[list[LayoutEvent]],
    widths: list[list[float]],
    bar_indices: Sequence[Sequence[int]],
    *,
    terminal_punctuation_by_row: Sequence[bool],
    skip_connector_indices_by_row: Sequence[frozenset[int]],
) -> None:
    """Merge singleton notes and exact single-owner columns on the same timeline.

    One-note measures require equal source onsets. Multi-column measures additionally
    require identical preceding measure lengths and a one-beat difference here.
    Only the latter assign beat-column ownership.
    """
    if len(rows) != 2 or not bar_indices or len({len(b) for b in bar_indices}) != 1:
        return
    onsets = [Fraction(), Fraction()]
    prior_match = True
    for ordinal, slices in enumerate(iter_shared_measure_slices(bar_indices)):
        durations: list[Fraction] = []
        starts: list[Fraction] = []
        for voice, (row, span) in enumerate(zip(rows, slices, strict=True)):
            start, end = span.start, span.stop
            # A hidden or block event in the prefix disqualifies every later measure.
            if any(i.block is not None or i.event.kind == Kind.HIDDEN_REST for i in row[start:end]):
                return
            content_start = start + int(row[start].event.kind == Kind.BARLINE)
            if content_start > start and end > start:
                onsets[voice] += event_duration_fraction(row[start].event)
            starts.append(onsets[voice])
            duration = sum(
                (event_duration_fraction(i.event) for i in row[content_start:end]), Fraction()
            )
            durations.append(duration)
            onsets[voice] += duration

        preceding_equal = prior_match
        prior_match = prior_match and durations[0] == durations[1]
        count = slices[0].stop - slices[0].start - 1
        codes = frozenset(r[b.start].event.code for r, b in zip(rows, slices, strict=True))
        if (
            count < 1
            or starts[0] != starts[1]
            or len(codes) > 1
            and not codes <= _MIXED_ENTRIES
            or ordinal == len(bar_indices[0]) - 1
            and any(terminal_punctuation_by_row[:2])
            or count > 1
            and (not preceding_equal or abs(durations[0] - durations[1]) != 1)
        ):
            continue
        for voice, (row, span) in enumerate(zip(rows, slices, strict=True)):
            start, end = span.start, span.stop
            steps = widths[voice][span]
            events = tuple(item.event for item in row[start + 1 : end])
            if (
                row[start].event.kind != Kind.BARLINE
                or row[end].event.kind != Kind.BARLINE
                or len(events) != count
                or len(steps) != count + 1
                or any(not isfinite(w) or w <= 0 for w in steps)
                or any(start <= i < end for i in skip_connector_indices_by_row[voice])
                or any(event.index < 0 for event in events)
            ):
                break
            if count == 1:
                if events[0].kind not in {Kind.NOTE, Kind.REST} or (events[0].grace_reservation):
                    break
            else:
                columns = singleton_exact_beat_columns(events)
                if columns is None or tuple(map(id, columns)) != tuple(map(id, events)):
                    break
        else:
            parts = (w[s] for w, s in zip(widths, slices, strict=True))
            shared = list(map(max, zip(*parts, strict=True)))
            for row, row_widths, span in zip(rows, widths, slices, strict=True):
                row_widths[span] = shared
                if count > 1:
                    for column, item in enumerate(row[span.start + 1 : span.stop]):
                        item.shared_beat_column = (ordinal, column)

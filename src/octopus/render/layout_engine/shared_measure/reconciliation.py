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
from ..width_partition import (
    partition_shared_measure_widths,
)
from .models import MeasureReconciliationContext, MeasureSlice
from .policies import (
    allocate_shared_measure_deficit,
    apply_target_connector_reserve,
    find_punctuation_reserve,
    normalize_shared_measure_policies,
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


def reconcile_shared_measure_voice_widths(
    target: Sequence[float],
    current: Sequence[float],
    target_content: Sequence[LayoutEvent],
    current_content: Sequence[LayoutEvent],
    *,
    context: MeasureReconciliationContext,
) -> list[float]:
    """Choose and adjust one secondary voice's replacement interval widths."""
    target_row, current_row = context.target_row, context.current_row
    target_start, current_start = context.target_start, context.current_start
    target_end, current_end = context.target_end, context.current_end
    target_voice, voice = context.target_voice_index, context.current_voice_index
    final = context.bar_ordinal == context.final_bar_ordinal
    shifted = context.uses_shifted_voice_grid
    compact = context.uses_compact_four_voice_grid
    deficit = context.deficit
    target_interval = int(target_row[target_start].event.kind == Kind.BARLINE)
    current_interval = int(current_row[current_start].event.kind == Kind.BARLINE)
    target_content_start = target_start + target_interval
    current_content_start = current_start + current_interval
    replacement = list(current)
    source = [item.event for item in target_content]
    events = [item.event for item in current_content]
    kinds = tuple(e.kind for e in events)
    rests_only = bool(events) and all(k in {Kind.REST, Kind.HIDDEN_REST} for k in kinds)
    extra = len(target) - len(current)
    dotted = bool(source and source[0].duration_dots)
    punctuation = context.punctuation_indices_by_row
    skipped = context.skip_indices_by_row
    if final and context.terminal_punctuation_by_row[voice]:
        pass
    elif (
        context.punctuation_voice is not None
        and events
        and events[0].duration_dots
        and all(i in skipped[voice] for i in range(current_content_start + 1, current_end))
    ):
        replacement[current_interval] += deficit
    elif (
        events
        and len(source) >= 2
        and current_end - 1 in punctuation[voice]
        and "(" in events[0].code
        and events[0].pitch == source[0].pitch
        and not events[0].duration_dots
        and dotted
    ):
        addition = target[target_interval] - replacement[current_interval]
        replacement[current_interval] += addition
        replacement[-1] += deficit - addition
    elif (
        shifted
        and len(events) == len(source) + 1
        and dotted
        and target_end - 1 in punctuation[target_voice]
    ) or (
        (shifted or compact)
        and extra == 0
        and len(source) >= 2
        and events
        and source[-1].code.endswith(")")
        and "(" in source[-2].code
        and target_content_start + len(source) - 1 in skipped[target_voice]
    ):
        replacement[current_interval] += deficit
    elif extra == 0 and (
        rests_only
        and (
            context.uses_primary_spanning_hook_grid
            or target_row[target_content_start].event.duration_dots
        )
        or target_row[target_content_start].event.duration_dots
        and current_content_start + 1 < current_end
        and current_row[current_content_start + 1].event.kind == Kind.EXTENSION
        or shifted
        and dotted
        and source[-1].kind == Kind.HIDDEN_REST
        or [e.accidental for e in source if e.accidental is not None] == ["$", "="]
        or context.uses_primary_parallel_voice_denominator
        and any(e.duration_dots for e in source)
        and not any(e.duration_dots for e in events)
    ):
        replacement = list(target)
    elif len(events) == 2 and events[0].duration_dots and len(source) >= 4:
        split = current_interval + 2
        replacement = [
            *target[:current_interval],
            sum(target[current_interval:split]),
            sum(target[split:]),
        ]
    elif (
        final
        and extra == 1
        and (
            rests_only
            and len(source) >= 2
            and all(e.duration_slashes for e in source[-2:])
            or kinds == (*_HELD_REST, Kind.HIDDEN_REST)
        )
    ):
        # The hidden terminal or rest absorbs the last sibling column.
        replacement = list(target[: len(current)])
    elif (
        extra == 1
        and kinds == _HELD_REST
        and tuple(e.kind for e in source) == (*_HELD_NOTE, _NOTE, _NOTE)
    ):
        pass
    elif (
        extra == 1
        and len(events) == 3
        and len(source) >= 3
        and all("(" in group[0].code and ")" in group[1].code for group in (events, source))
        and not any(c in events[2].code for c in "()")
        and all(e.duration_slashes for e in events[:2])
    ):
        # Align the bare note after the short pair to the second group column.
        replacement = [*target[:3], sum(target) - sum(target[:3])]
    elif extra > 0:
        replacement = partition_shared_measure_widths_by_duration(
            target,
            current,
            target_row[target_start:target_end],
            current_row[current_start:current_end],
            allow_current_rests=True,
            allow_partial_boundaries=(compact or context.allows_partial_boundaries),
            allow_shorter_current=context.allows_shorter_measure_projection,
        ) or partition_shared_measure_widths(target, current)
    else:
        replacement = allocate_shared_measure_deficit(current, deficit)
    replacement = transfer_terminal_cap_excess(
        replacement,
        current_content,
        target_content,
        raw_terminal_width=context.terminal_cap,
    )
    if context.allows_partial_boundaries:
        replacement = release_partial_boundary_reserves(
            replacement,
            current_row,
            start=current_start,
            end=current_end,
        )
    return replacement


__all__ = ["MeasureReconciliationContext", "reconcile_shared_measure_voice_widths"]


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
    uses_primary_spanning_hook_grid: bool = False,
    uses_primary_parallel_voice_denominator: bool = False,
    allows_partial_boundaries: bool = False,
    allows_shorter_measure_projection: bool = False,
    natural_measure_widths: Sequence[float] | None = None,
) -> list[tuple[float, ...]]:
    for row in rows:
        for item in row:
            item.shared_beat_column = None
    widths = [list(profile.interval_widths) for profile in profiles]
    bar_indices = measure_barline_indices(rows)
    if not bar_indices or len({len(indices) for indices in bar_indices}) != 1:
        return [tuple(items) for items in widths]
    policies = normalize_shared_measure_policies(
        len(rows),
        punctuation_indices_by_row,
        terminal_punctuation_by_row,
        skip_indices_by_row,
        skip_connector_indices_by_row,
    )
    dedicated = (
        uses_shifted_voice_grid
        or uses_compact_four_voice_grid
        or uses_primary_spanning_hook_grid
        or uses_primary_parallel_voice_denominator
        or allows_partial_boundaries
        or allows_shorter_measure_projection
        or natural_measure_widths is not None
    )
    if len(rows) == len(profiles) == 2 and not dedicated:
        _merge_compatible_singleton_onset_widths(
            rows,
            widths,
            bar_indices,
            terminal_punctuation_by_row=policies.terminal_punctuation_by_row,
            skip_connector_indices_by_row=policies.skip_connector_indices_by_row,
        )
    natural = _normalize_natural_measure_widths(natural_measure_widths, bar_indices, widths)

    def content(v: int, span: MeasureSlice) -> list[LayoutEvent]:
        row = rows[v]
        first = span.start + int(row[span.start].event.kind == Kind.BARLINE)
        return row[first : span.end]

    for ordinal, slices in enumerate(iter_shared_measure_slices(bar_indices, widths)):
        owner = select_target_measure_index(slices)
        punct, reserve = find_punctuation_reserve(
            slices,
            owner,
            policies.punctuation_indices_by_row,
            policies.skip_connector_indices_by_row,
        )
        span = slices[owner]
        if reserve is not None:
            widths[owner], span = apply_target_connector_reserve(span, widths[owner], reserve)
        target = span.widths
        if natural is not None:
            target = _rescale_measure_widths(target, natural[ordinal])
            widths[owner][span.start : span.end] = target
        total = sum(target)
        source = content(owner, span)
        for v, part in enumerate(slices):
            deficit = total - sum(part.widths)
            if v == owner or deficit <= GEOMETRY_EPSILON:
                continue
            context = MeasureReconciliationContext(
                target_row=rows[owner],
                current_row=rows[v],
                target_start=span.start,
                target_end=span.end,
                current_start=part.start,
                current_end=part.end,
                target_voice_index=owner,
                current_voice_index=v,
                bar_ordinal=ordinal,
                final_bar_ordinal=len(bar_indices[0]) - 1,
                deficit=deficit,
                punctuation_voice=punct,
                terminal_punctuation_by_row=policies.terminal_punctuation_by_row,
                punctuation_indices_by_row=policies.punctuation_indices_by_row,
                skip_indices_by_row=policies.skip_indices_by_row,
                uses_shifted_voice_grid=uses_shifted_voice_grid,
                uses_compact_four_voice_grid=uses_compact_four_voice_grid,
                uses_primary_spanning_hook_grid=uses_primary_spanning_hook_grid,
                uses_primary_parallel_voice_denominator=uses_primary_parallel_voice_denominator,
                allows_partial_boundaries=allows_partial_boundaries,
                allows_shorter_measure_projection=allows_shorter_measure_projection,
                terminal_cap=profiles[v].raw_terminal_width,
            )
            widths[v][part.start : part.end] = reconcile_shared_measure_voice_widths(
                target, part.widths, source, content(v, part), context=context
            )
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
    for ordinal, slices in enumerate(iter_shared_measure_slices(bar_indices, widths)):
        durations: list[Fraction] = []
        starts: list[Fraction] = []
        for voice, (row, span) in enumerate(zip(rows, slices, strict=True)):
            start, end = span.start, span.end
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
        count = slices[0].end - slices[0].start - 1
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
            start, end = span.start, span.end
            events = tuple(item.event for item in row[start + 1 : end])
            if (
                row[start].event.kind != Kind.BARLINE
                or row[end].event.kind != Kind.BARLINE
                or len(events) != count
                or len(span.widths) != count + 1
                or any(not isfinite(w) or w <= 0 for w in span.widths)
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
            shared = [max(pair) for pair in zip(slices[0].widths, slices[1].widths, strict=True)]
            for row, row_widths, span in zip(rows, widths, slices, strict=True):
                row_widths[span.start : span.end] = shared
                if count > 1:
                    for column, item in enumerate(row[span.start + 1 : span.end]):
                        item.shared_beat_column = (ordinal, column)


def _normalize_natural_measure_widths(
    natural_widths: Sequence[float] | None,
    bar_indices: Sequence[Sequence[int]],
    widths: Sequence[Sequence[float]],
) -> tuple[float, ...] | None:
    """Scale natural beat-grid widths to the current shared interval budget."""
    if natural_widths is None or not natural_widths:
        return None
    measure_count = len(bar_indices[0]) if bar_indices else 0
    if len(natural_widths) != measure_count or any(width <= 0 for width in natural_widths):
        return None
    natural_total = sum(natural_widths)
    current_total = sum(
        max(sum(span.widths) for span in spans)
        for spans in iter_shared_measure_slices(bar_indices, widths)
    )
    if natural_total <= 0 or current_total <= 0:
        return None
    scale = current_total / natural_total
    return tuple(width * scale for width in natural_widths)


def _rescale_measure_widths(widths: Sequence[float], target_total: float) -> tuple[float, ...]:
    """Keep a target row's interval shape while changing its measure total."""
    current_total = sum(widths)
    if not widths or current_total <= 0:
        return tuple(widths)
    scale = target_total / current_total
    return tuple(width * scale for width in widths)

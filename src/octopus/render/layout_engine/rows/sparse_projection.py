"""Sparse shared-row projection and authority partitioning."""

from __future__ import annotations

from bisect import bisect_right
from itertools import accumulate, pairwise
from math import fsum

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent, PageMetrics
from ..hidden.hidden_streams import event_duration_fraction
from ..intrinsic.builder import build_legacy_intrinsic_profile
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import SharedMeasures, measure_spans, row_barline_indices
from ..signatures import duration_boundaries
from ..visibility import is_synthetic_hidden_rest_placeholder
from .projection import place_row
from .row_signatures import row_event_onsets


def project_sparse_leading_rows_from_continuation(
    voice_rows: list[list[list[LayoutEvent]]],
    *,
    metrics: PageMetrics,
    left: float,
    lyric_text_by_voice: dict[int, dict[tuple[int, int], tuple[str, ...]]],
) -> None:
    system_rows = [row for rows in voice_rows for row in rows]
    def profile(row: list[LayoutEvent]) -> LegacyIntrinsicProfile:
        return build_legacy_intrinsic_profile(
            row, metrics=metrics, left=left,
            lyric_text_by_event=lyric_text_by_voice.get(row[0].voice, {}),
        )

    authority_row = max(system_rows, key=len)
    authority_profile = profile(authority_row)
    authority_bars = measure_spans(row_barline_indices(authority_row))
    denominator = authority_profile.denominator
    if denominator <= 0:
        return
    right = float(metrics.width - metrics.margin_right + 3)
    scale = (right - left + 14.0) / denominator
    for row in system_rows:
        if row is authority_row or len(row) >= len(authority_row):
            continue
        row_profile = profile(row)
        row_bars = measure_spans(row_barline_indices(row))
        if len(row_bars) != len(authority_bars):
            continue
        projected: list[float] = []
        for source, part in zip(authority_bars, row_bars, strict=True):
            target, current = authority_row[source], row[part]
            shared_bar = (
                target and current and target[0].event.kind == current[0].event.kind
                == MusicTokenKind.BARLINE
            )
            widths = list(authority_profile.interval_widths[source])
            prefix = widths[:1] if shared_bar else []
            skip = len(prefix)
            if current[skip:] and is_synthetic_hidden_rest_placeholder(current[-1].event):
                replacement = _partition_hidden_tail_authority_widths(
                    widths[skip:], target[skip:], current[skip:]
                )
            else:
                replacement = _partition_centered_authority_widths(
                    widths[skip:], len(row_profile.interval_widths[part][skip:])
                )
            if replacement is None:
                break
            projected.extend((*prefix, *replacement))
        else:
            if len(projected) != len(row_profile.interval_widths):
                continue
            middle = (left + fsum(projected[:i]) * scale for i in range(1, len(row) - 1))
            xs = [left, *middle, right] if len(row) > 1 else [right]
            place_row(row, xs, scale, "sparse")


def _partition_hidden_tail_authority_widths(
    target_widths: list[float],
    target_items: list[LayoutEvent],
    current_items: list[LayoutEvent],
) -> list[float] | None:
    boundaries = duration_boundaries(event_duration_fraction(i.event) for i in target_items)
    if not boundaries or not target_widths or len(current_items) < 2:
        return None
    cuts = [0]
    for item in current_items[:-1]:
        end = boundaries[cuts[-1]] + event_duration_fraction(item.event)
        stop = bisect_right(boundaries, end) - 1
        if not cuts[-1] < stop < len(target_widths):
            return None
        cuts.append(stop)
    cuts.append(len(target_widths))
    return [fsum(target_widths[a:b]) for a, b in pairwise(cuts)]


def _partition_centered_authority_widths(
    target_widths: list[float],
    group_count: int,
) -> list[float] | None:
    if group_count <= 0 or len(target_widths) < group_count:
        return None
    base, remainder = divmod(len(target_widths), group_count)
    # Distribute one extra slot to each central group, preferring the left on ties.
    start = (group_count - remainder) // 2
    sizes = (base + int(start <= i < start + remainder) for i in range(group_count))
    return [fsum(target_widths[a:b]) for a, b in pairwise(accumulate(sizes, initial=0))]


def project_sparse_hidden_measure_widths(
    rows: list[list[LayoutEvent]],
    widths: list[tuple[float, ...]], grid: SharedMeasures | None = None,
) -> list[tuple[float, ...]]:
    if len({len(row) for row in rows}) == 1:
        return widths
    projected = [list(items) for items in widths]
    for measure in (grid or SharedMeasures(rows)).complete:
        parts = []
        for row, span in zip(rows, measure, strict=True):
            first = span.start + int(row[span.start].event.kind == MusicTokenKind.BARLINE)
            parts.append((first, row[first:span.stop]))

        # Only the longest eligible voice can supply extra subdivisions. Ties keep row order.
        sizes = [len(items) for _, items in parts]
        hidden = [i for i, (_, items) in enumerate(parts)
                  if items and items[-1].event.kind == MusicTokenKind.HIDDEN_REST]
        if not hidden:
            continue
        longest = sizes.index(max(sizes))
        hidden_owner = max(hidden, key=sizes.__getitem__)
        onsets = [row_event_onsets(items) for _, items in parts]
        for i, (start, content) in enumerate(parts):
            v = longest if i in hidden else hidden_owner
            if sizes[i] < 2 or sizes[v] < sizes[i] + 3:
                continue
            source = projected[v][parts[v][0]:measure[v].stop]
            cuts: list[int] = []
            for item, beat in zip(content, onsets[i], strict=True):
                index = bisect_right(onsets[v], beat) - 1
                if i in hidden and item is content[-1]:
                    index = sizes[v] - 2
                cuts.append(max(index, cuts[-1] + 1) if cuts else index)
            if cuts[-1] >= sizes[v]:
                continue
            cuts.append(sizes[v])
            replacement = [sum(source[a:b]) for a, b in pairwise(cuts)]
            if measure[i].start != start:
                replacement.insert(0, projected[v][measure[v].start])
            projected[i][measure[i]] = replacement
    return [tuple(items) for items in projected]


__all__ = [
    "project_sparse_hidden_measure_widths",
    "project_sparse_leading_rows_from_continuation",
]

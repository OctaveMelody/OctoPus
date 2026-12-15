"""Sparse shared-row projection and authority partitioning."""

from __future__ import annotations

from bisect import bisect_right
from fractions import Fraction
from itertools import accumulate, pairwise
from math import fsum

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent, PageMetrics
from ..hidden.hidden_streams import event_duration_fraction
from ..intrinsic.builder import build_legacy_intrinsic_profile
from ..profiles import LegacyIntrinsicProfile
from ..shared_measure.slicing import measure_barline_indices, measure_spans, row_barline_indices
from ..visibility import is_synthetic_hidden_rest_placeholder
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
            row[0].x = left
            for index, item in enumerate(row[1:-1], start=1):
                item.x = left + fsum(projected[:index]) * scale
            row[-1].x = right
            for item in row:
                item.projection_scale = scale
                item.projection_kind = "sparse"


def _partition_hidden_tail_authority_widths(
    target_widths: list[float],
    target_items: list[LayoutEvent],
    current_items: list[LayoutEvent],
) -> list[float] | None:
    if not target_widths or len(current_items) < 2:
        return None
    target_boundaries = [Fraction()]
    for item in target_items:
        duration = event_duration_fraction(item.event)
        if duration <= 0:
            return None
        target_boundaries.append(target_boundaries[-1] + duration)
    groups: list[float] = []
    cursor = 0
    for item in current_items[:-1]:
        duration = event_duration_fraction(item.event)
        if duration <= 0:
            return None
        desired_end = target_boundaries[cursor] + duration
        end = bisect_right(target_boundaries, desired_end) - 1
        if end == cursor:
            return None
        groups.append(fsum(target_widths[cursor:end]))
        cursor = end
    if cursor >= len(target_widths):
        return None
    groups.append(fsum(target_widths[cursor:]))
    return groups if len(groups) == len(current_items) else None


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
    widths: list[tuple[float, ...]],
) -> list[tuple[float, ...]]:
    if len({len(row) for row in rows}) == 1:
        return widths
    spans = [measure_spans(bars) for bars in measure_barline_indices(rows)]
    if not spans or len({len(row) for row in spans}) != 1:
        return widths

    projected = [list(items) for items in widths]
    for measure in zip(*spans, strict=True):
        parts = []
        for row, span in zip(rows, measure, strict=True):
            first = span.start + int(row[span.start].event.kind == MusicTokenKind.BARLINE)
            parts.append((first, row[first:span.stop]))

        for voice_index, (content_start, content) in enumerate(parts):
            if len(content) < 2:
                continue
            current_has_hidden_tail = content[-1].event.kind == MusicTokenKind.HIDDEN_REST
            candidates = (
                i for i, (_, items) in enumerate(parts)
                if len(items) >= len(content) + 3
                and (current_has_hidden_tail or items[-1].event.kind == MusicTokenKind.HIDDEN_REST)
            )
            v = max(candidates, key=lambda i: len(parts[i][1]), default=None)
            if v is None:
                continue
            begin, authority = parts[v]
            authority_widths = projected[v][begin:measure[v].stop]
            authority_onsets = row_event_onsets(authority)
            mapped_indices: list[int] = []
            for item, beat in zip(content, row_event_onsets(content), strict=True):
                index = bisect_right(authority_onsets, beat) - 1
                if item is content[-1] and current_has_hidden_tail:
                    index = len(authority) - 2
                if mapped_indices:
                    index = max(index, mapped_indices[-1] + 1)
                if index >= len(authority):
                    break
                mapped_indices.append(index)
            if len(mapped_indices) != len(content):
                continue

            boundaries = [*mapped_indices, len(authority)]
            replacement = [
                sum(authority_widths[left:right]) for left, right in pairwise(boundaries)
            ]
            span = measure[voice_index]
            if span.start != content_start:
                replacement.insert(0, projected[v][measure[v].start])
            if len(replacement) == span.stop - span.start:
                projected[voice_index][span] = replacement
    return [tuple(items) for items in projected]


__all__ = [
    "project_sparse_hidden_measure_widths",
    "project_sparse_leading_rows_from_continuation",
]

"""Sparse shared-row projection and authority partitioning."""

from __future__ import annotations

from bisect import bisect_right
from fractions import Fraction
from itertools import pairwise
from math import fsum

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent, PageMetrics
from ..hidden.hidden_streams import event_duration_fraction
from ..intrinsic.builder import build_legacy_intrinsic_profile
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
    authority_row = max(system_rows, key=len)
    authority_profile = build_legacy_intrinsic_profile(
        authority_row,
        metrics=metrics,
        left=left,
        lyric_text_by_event=lyric_text_by_voice.get(authority_row[0].voice, {}),
    )
    authority_bars = measure_spans(row_barline_indices(authority_row))
    denominator = authority_profile.denominator
    if denominator <= 0:
        return
    right = float(metrics.width - metrics.margin_right + 3)
    scale = (right - left + 14.0) / denominator
    for row in system_rows:
        if row is authority_row or len(row) >= len(authority_row):
            continue
        row_profile = build_legacy_intrinsic_profile(
            row,
            metrics=metrics,
            left=left,
            lyric_text_by_event=lyric_text_by_voice.get(row[0].voice, {}),
        )
        row_bars = measure_spans(row_barline_indices(row))
        if len(row_bars) != len(authority_bars):
            continue
        projected: list[float] = []
        for source, part in zip(authority_bars, row_bars, strict=True):
            target_widths = list(authority_profile.interval_widths[source])
            current_widths = list(row_profile.interval_widths[part])
            target_items = authority_row[source]
            current_items = row[part]
            starts_with_bar = (
                bool(target_items)
                and bool(current_items)
                and target_items[0].event.kind == MusicTokenKind.BARLINE
                and current_items[0].event.kind == MusicTokenKind.BARLINE
            )
            prefix = target_widths[:1] if starts_with_bar else []
            target_content_widths = target_widths[len(prefix) :]
            target_content = target_items[len(prefix) :]
            current_content_widths = current_widths[len(prefix) :]
            current_content = current_items[len(prefix) :]
            if current_content and is_synthetic_hidden_rest_placeholder(current_content[-1].event):
                replacement = _partition_hidden_tail_authority_widths(
                    target_content_widths,
                    target_content,
                    current_content,
                )
            else:
                replacement = _partition_centered_authority_widths(
                    target_content_widths,
                    len(current_content_widths),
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
    group_sizes = [base] * group_count
    center_order = sorted(
        range(group_count),
        key=lambda index: (abs(index - (group_count - 1) / 2), index),
    )
    for index in center_order[:remainder]:
        group_sizes[index] += 1
    result: list[float] = []
    start = 0
    for size in group_sizes:
        result.append(fsum(target_widths[start : start + size]))
        start += size
    return result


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
        slices = []
        for row, part in zip(rows, measure, strict=True):
            start, end = part.start, part.stop
            content_start = start + int(row[start].event.kind == MusicTokenKind.BARLINE)
            slices.append((start, end, content_start, row[content_start:end]))

        for voice_index, (start, end, content_start, content) in enumerate(slices):
            if len(content) < 2:
                continue
            current_has_hidden_tail = content[-1].event.kind == MusicTokenKind.HIDDEN_REST
            authority_index = max(
                (
                    index
                    for index, (_start, _end, _content_start, items) in enumerate(slices)
                    if index != voice_index
                    and len(items) >= len(content) + 3
                    and (
                        current_has_hidden_tail
                        or items[-1].event.kind == MusicTokenKind.HIDDEN_REST
                    )
                ),
                key=lambda index: len(slices[index][3]),
                default=None,
            )
            if authority_index is None:
                continue
            authority_start, authority_end, authority_content_start, authority = slices[
                authority_index
            ]
            authority_widths = projected[authority_index][authority_content_start:authority_end]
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
            if start != content_start:
                replacement.insert(0, projected[authority_index][authority_start])
            if len(replacement) == end - start:
                projected[voice_index][start:end] = replacement
    return [tuple(items) for items in projected]


__all__ = [
    "project_sparse_hidden_measure_widths",
    "project_sparse_leading_rows_from_continuation",
]

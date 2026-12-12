"""Coordinate ordinary and syllabic row projection, including cross-row carry."""

from __future__ import annotations

from dataclasses import replace

from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import (
    LayoutEvent,
    PageMetrics,
)
from octopus.render.layout_engine.cross_row_hooks import (
    plan_cross_row_hooks as _plan_cross_row_hooks,
)
from octopus.render.layout_engine.grid.grid_policies import (
    lyricless_alternating_extension_reserve_count as _alternating_extension_reserve_count,
)
from octopus.render.layout_engine.grid.grid_policies import (
    uses_lyricless_intrinsic_entry_grid as _uses_lyricless_intrinsic_entry_grid,
)
from octopus.render.layout_engine.intrinsic.builder import _uses_cjk_dual_verse_four_four_grid
from octopus.render.layout_engine.rows.row_projection import (
    project_ordinary_row as _project_ordinary_row,
)
from octopus.render.layout_engine.rows.row_signatures import row_lyric_profiles
from octopus.render.layout_engine.streams import uses_compound_meter as _uses_compound_meter
from octopus.render.layout_engine.syllabic.models import SyllabicRowRequest
from octopus.render.layout_engine.syllabic.planning import build_syllabic_projection_plan
from octopus.render.layout_engine.syllabic.projection import project_syllabic_row


def _justify_voice_rows(
    events: list[LayoutEvent],
    metrics: PageMetrics,
    *,
    note_start_x: float | None = None,
    grace_host_indices: frozenset[int] = frozenset(),
    grace_raw_by_host: dict[int, str] | None = None,
    reserves_lyric_dotted_notes: bool = False,
    legacy_intrinsic_source_lines: frozenset[int] = frozenset(),
    numbered_lyric_source_lines: frozenset[int] = frozenset(),
    legacy_lyric_text_by_event: dict[tuple[int, int], tuple[str, ...]] | None = None,
    bz_spill_placeholder_spans: frozenset[tuple[int, int]] = frozenset(),
    selects_structural_intrinsic_entries: bool = True,
) -> None:
    by_line: dict[int, list[LayoutEvent]] = {}
    for event in events:
        by_line.setdefault(event.line, []).append(event)
    left = metrics.note_start_x if note_start_x is None else note_start_x
    right = float(metrics.width - metrics.margin_right + 3)
    previous_legacy_scale: float | None = None
    rows = list(by_line.values())
    lyrics = legacy_lyric_text_by_event or {}
    graces = grace_raw_by_host or {}
    hooks = _plan_cross_row_hooks(rows, lyrics)
    closes = [any("ykh" in item.event.decorations for item in row) for row in rows]
    for row_index, row in enumerate(rows):
        if len(row) < 2:
            continue
        natural_left = row[0].x
        natural_right = row[-1].x
        if natural_right <= natural_left:
            continue
        target_left = (
            left
            + (10 if "zkh" in row[0].event.decorations else 0)
            + (
                7 * (1 + row[0].event.duration_slashes)
                if row[0].event.index in grace_host_indices
                else 0
            )
        )
        legacy_short_row = natural_right - natural_left < (right - left) * 0.7
        if legacy_short_row:
            legacy_shift = target_left - natural_left
            for event in row:
                event.style_x = event.x + legacy_shift
        first = row[0].event
        line = first.span.start.line
        intrinsic = line in legacy_intrinsic_source_lines or (
            selects_structural_intrinsic_entries
            and _uses_lyricless_intrinsic_entry_grid(row, lyrics)
        )
        inherits = row[-1].event.code == "|j" and previous_legacy_scale is not None
        fits = natural_right - natural_left <= right - target_left
        if intrinsic or inherits:
            spill = frozenset(
                index
                for index, item in enumerate(row[:-1])
                if item.event.raw == "{bz-placeholder}"
                and (item.event.span.start.offset, item.event.span.end.offset)
                in bz_spill_placeholder_spans
            )
            request = SyllabicRowRequest(
                row=row,
                metrics=metrics,
                left=left,
                right=right,
                lyric_text_by_event=lyrics,
                grace_host_indices=grace_host_indices,
                grace_raw_by_host=graces,
                bz_spill_placeholder_positions=spill,
                requested_scale=None,
                ragged=False,
                uses_lyricless_cross_row_cursor=hooks.uses_lyricless_cursor,
                reserves_lyric_dotted_notes=False,
                uses_numbered_cjk_verse_label=False,
                intrinsic_width_adjustment=0.0,
                terminal_cross_row_hook=False,
                localizes_cross_row_hook_opener=False,
                uses_lyricless_cross_row_compound_grid=False,
                uses_undivided_cross_row_hook_transfer=False,
            )
            if intrinsic:
                numbered = line in numbered_lyric_source_lines
                opening = (
                    "zkh" in first.decorations
                    and first.duration_slashes
                    and (
                        first.octave < 0
                        or first.kind == MusicTokenKind.REST
                        or (
                            _uses_compound_meter(metrics.time_sig)
                            and row[1].event.kind == MusicTokenKind.BARLINE
                        )
                    )
                    and not any(map(any, row_lyric_profiles(row, lyrics)))
                    and not closes[row_index]
                    and row_index + 1 < len(rows)
                    and closes[row_index + 1]
                )
                terminal = (
                    "zkh" in row[-2].event.decorations
                    and not row[-2].event.duration_slashes
                    and not closes[row_index]
                    and any(closes[row_index + 1 :])
                )
                continuation = (
                    row_index > 0
                    and row[-1].event.code == "|"
                    and "zkh" not in first.decorations
                    and _uses_cjk_dual_verse_four_four_grid(metrics, lyrics)
                )
                alternating = (
                    _alternating_extension_reserve_count(row, lyrics)
                    if selects_structural_intrinsic_entries
                    else 0
                )
                request = replace(
                    request,
                    reserves_lyric_dotted_notes=reserves_lyric_dotted_notes,
                    uses_numbered_cjk_verse_label=numbered,
                    intrinsic_width_adjustment=(
                        (9.0 if opening else 0.0)
                        + (9.0 if terminal else 0.0)
                        + (-9.0 if continuation else 0.0)
                        + hooks.width_adjustments.get(row_index, 0.0)
                        + hooks.lyric_to_lyricless_adjustments.get(row_index, 0.0)
                        - 9.0 * alternating
                        + (20.0 if numbered else 0.0)
                    ),
                    terminal_cross_row_hook=terminal,
                    localizes_cross_row_hook_opener=row_index in hooks.lyric_to_lyricless_openers,
                    uses_lyricless_cross_row_compound_grid=row_index in hooks.lyricless_rows,
                    uses_undivided_cross_row_hook_transfer=row_index in hooks.width_adjustments,
                )
            elif fits:
                inherited = replace(request, requested_scale=previous_legacy_scale, ragged=True)
                if _justify_legacy_syllabic_row(inherited) is not None:
                    continue
            # An inherited scale can still overflow once fixed grace widths are included.
            previous_legacy_scale = _justify_legacy_syllabic_row(request)
            continue

        previous_legacy_scale = None
        if row[-1].event.code == "|j" and fits:
            shift = target_left - natural_left
            for event in row:
                event.x += shift
            continue
        _project_ordinary_row(
            row,
            natural_left=natural_left,
            natural_right=natural_right,
            target_left=target_left,
            right=right,
            grace_raw_by_host=graces,
        )


def _justify_legacy_syllabic_row(request: SyllabicRowRequest) -> float | None:
    style_row = [replace(item) for item in request.row]
    _justify_voice_rows(
        style_row[:-1] if style_row[-1].event.code == "|w" else style_row,
        request.metrics,
        note_start_x=request.left,
        selects_structural_intrinsic_entries=False,
    )
    positions = tuple(item.style_x if item.style_x is not None else item.x for item in style_row)
    plan = build_syllabic_projection_plan(request, positions)
    if plan is None:
        return None
    project_syllabic_row(plan)
    return plan.scale

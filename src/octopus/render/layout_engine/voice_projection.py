"""Coordinate ordinary and syllabic row projection, including cross-row carry."""

from __future__ import annotations

from dataclasses import replace

from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent

from .cross_row_hooks import plan_cross_row_hooks
from .grid import grid_policies as grid
from .intrinsic.builder import uses_cjk_grid
from .rows.row_projection import project_ordinary_row
from .rows.row_signatures import lyricless_hook, row_lyric_hosts
from .streams import _visual_rows, first_meter, is_compound_meter
from .syllabic.models import SyllabicRowRequest
from .syllabic.planning import build_syllabic_projection_plan
from .syllabic.projection import project_syllabic_row
from .system_state import _SystemLayoutState


def _justify_voice_rows(
    events: list[LayoutEvent], state: _SystemLayoutState, voice_index: int, left: float,
    intrinsic_lines: frozenset[int], numbered_lines: frozenset[int],
    lyrics: dict[tuple[int, int], tuple[str, ...]],
    spill_spans: frozenset[tuple[int, int]],
) -> None:
    metrics, right = state.metrics, state.right
    meter = first_meter(metrics.time_sig)
    graces = state.shared_grace_raw_by_voice[voice_index]
    grace_hosts = frozenset(graces)
    voices = state.system.voices
    reserve_dots = len(voices) > 1 and voices[voice_index].voice == 0
    by_line = _visual_rows(events)
    previous_legacy_scale: float | None = None
    rows = list(by_line.values())
    hooks = plan_cross_row_hooks(rows, lyrics)
    closes = hooks.closes
    for row_index, row in enumerate(rows):
        if len(row) < 2 or row[-1].x <= row[0].x:
            continue
        first = row[0].event
        line = first.span.start.line
        target_left = left + (10 if "zkh" in first.decorations else 0)
        if first.index in graces:
            target_left += 7 * (1 + first.duration_slashes)
        intrinsic = line in intrinsic_lines or grid.uses_lyricless_intrinsic_entry_grid(
            row, lyrics
        )
        ragged = row[-1].event.code == "|j"
        fits = row[-1].x - row[0].x <= right - target_left
        if intrinsic or (ragged and previous_legacy_scale is not None):
            spill = frozenset(
                i for i, item in enumerate(row[:-1])
                if item.event.raw == "{bz-placeholder}"
                and (item.event.span.start.offset, item.event.span.end.offset) in spill_spans
            )
            request = SyllabicRowRequest(
                row, metrics, left, right, lyrics, requested_scale=None, ragged=False,
                grace_host_indices=grace_hosts, grace_raw_by_host=graces,
                bz_spill_placeholder_positions=spill, shared_voices=len(voices) > 1,
            )
            if intrinsic:
                numbered = line in numbered_lines
                opening = (
                    lyricless_hook(row, row_lyric_hosts(row, lyrics))
                    and first.duration_slashes
                    and (
                        first.octave < 0
                        or first.kind == MusicTokenKind.REST
                        or (
                            is_compound_meter(meter)
                            and row[1].event.kind == MusicTokenKind.BARLINE
                        )
                    )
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
                    and any(len(texts) >= 2 for texts in lyrics.values())
                    and uses_cjk_grid(meter, metrics.note_start_x, lyrics)
                )
                alternating = grid.lyricless_alternating_extension_reserve_count(row, lyrics)
                request = replace(
                    request,
                    reserves_lyric_dotted_notes=reserve_dots,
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
                )
            elif fits:
                inherited = replace(request, requested_scale=previous_legacy_scale, ragged=True)
                if _justify_legacy_syllabic_row(inherited) is not None:
                    continue
            # An inherited scale can still overflow once fixed grace widths are included.
            previous_legacy_scale = _justify_legacy_syllabic_row(request)
            continue

        previous_legacy_scale = None
        if ragged and fits:
            shift = target_left - row[0].x
            for event in row:
                event.x += shift
        else:
            project_ordinary_row(
                row, natural_left=row[0].x, natural_right=row[-1].x,
                target_left=target_left, right=right, grace_raw_by_host=graces,
            )


def _justify_legacy_syllabic_row(request: SyllabicRowRequest) -> float | None:
    plan = build_syllabic_projection_plan(request)
    if plan is None:
        return None
    project_syllabic_row(plan)
    return plan.scale

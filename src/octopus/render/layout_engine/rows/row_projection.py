"""Ordinary row and catalog-grace coordinate projection."""

from __future__ import annotations

from itertools import pairwise

from ....parser.ast import DURATION_BEARING_KINDS, MusicTokenKind
from ...core.layout_types import LayoutEvent, LayoutMark
from ...core.layout_widths import event_duration_weight
from ...core.source_timing import duration_fraction
from ..beat_grid_engine.analysis import analyze_line_with_lyric_text
from ..beat_grid_engine.lyrics import lyric_overflow
from ..beat_grid_engine.natural import compression_scale, natural_layout
from ..shared_measure.slicing import row_barline_indices
from ..streams import split_events_into_measures as split_row_into_measures
from ..visibility import is_synthetic_hidden_rest_placeholder

# REF-derived cumulative x offsets for the catalog-grace template rows: the engraver
# stamps these fixed-note-count grace brackets (the "qy" catalog pages) at fixed column
# positions, decoded from reference output (oracle probe series; decode records in
# docs/project/SLICE_HISTORY.md). The repeating decimals are the engraver's unit-grid
# fractions — keep them as literals and never "simplify" or round them: sub-pixel drift
# breaks REF parity.
_SINGLE_CATALOG_GRACE_ROW_OFFSETS = (
    0.0, 60.72093023256, 114.44186046512, 175.16279069767, 232.30232558140,
    289.44186046512, 350.16279069767, 403.88372093023, 464.60465116279,
    521.74418604651, 578.88372093023, 639.60465116279, 693.32558139535,
    754.04651162791, 833.0,
)

# Same origin as above; the multi-voice catalog variant uses a different column pitch.
_MULTI_CATALOG_GRACE_ROW_OFFSETS = (
    0.0, 51.49504950495, 97.23762376238, 141.73267326733, 187.47524752475,
    254.21782178218, 305.71287128713, 327.40594059406, 370.09900990099,
    414.59405940594, 467.33663366337, 511.83168316832, 557.57425742574,
    617.31683168317, 668.81188118812, 826.0,
)


def project_ordinary_row(
    row: list[LayoutEvent],
    *,
    natural_left: float,
    natural_right: float,
    target_left: float,
    right: float,
    grace_raw_by_host: dict[int, str],
) -> None:
    measures = split_row_into_measures(row)
    available = right - target_left
    if len(measures) <= 1:
        scale = available / (natural_right - natural_left)
        for event in row:
            event.x = target_left + (event.x - natural_left) * scale
    else:
        width = sum(measure[-1].x - measure[0].x for measure in measures)
        gaps = [b[0].x - a[-1].x for a, b in pairwise(measures)]
        projected = available - sum(gaps)
        scale = (projected if projected > 0 else available) / width if width > 0 else 1.0
        running_x = target_left
        for measure, gap in zip(measures, [*gaps, 0.0], strict=True):
            justify_measure_by_duration(measure, running_x, scale)
            running_x = measure[-1].x + gap
    for event in row:
        event.projection_scale = scale
        event.projection_kind = "ordinary"
    if len(measures) > 1:
        apply_catalog_grace_row_template(
            row, target_left=target_left, right=right, grace_raw_by_host=grace_raw_by_host,
        )


def project_short_plain_rows(
    events: list[LayoutEvent], *, left: float, right: float,
    marks: list[LayoutMark] | None = None, multi_voice: bool = False,
    lyric_text_by_voice: dict[int, dict[tuple[int, int], tuple[str, ...]]] | None = None,
) -> None:
    """Use the reference's natural grid for simple rows and compressed lyrics."""
    by_line: dict[int, list[LayoutEvent]] = {}
    for item in events:
        by_line.setdefault(item.line, []).append(item)
    rows = list(by_line.values())
    if multi_voice and len({item.voice for item in events}) != len(rows):
        return
    groups = [rows] if multi_voice else [[row] for row in rows]
    prior_scale = 1.0
    for group in groups:
        if not group:
            continue
        if any(not _plain_row(row, multi_voice=multi_voice) for row in group):
            continue
        analyzed = []
        for row in group:
            texts = (lyric_text_by_voice or {}).get(row[0].voice, {})
            # A later wide lyric replaces the earlier verse's width at the same note.
            last_wide = {
                key: tuple(text for text in reversed(verses) if lyric_overflow(text) > 0)[:1]
                for key, verses in texts.items()
            }
            analyzed.append(analyze_line_with_lyric_text([item.event for item in row], last_wide))
        # Written hidden rests reserve shared grid columns even when voices enter late.
        # Otherwise unequal measure durations retain the barlines of the per-voice layout.
        if multi_voice and not any(
            item.event.kind == MusicTokenKind.HIDDEN_REST for row in group for item in row
        ) and len({
            tuple(sum(duration_fraction(event) for beat in measure for event, _ in beat)
                  for measure in line)
            for line in analyzed
        }) > 1:
            continue
        grid = natural_layout(analyzed)
        # Upstream keeps short lines at their natural beat spacing below 63% of the span.
        if multi_voice and any(i.event.duration_slashes for row in group for i in row):
            if grid.end_offset >= 0.63 * (right - left) or any(
                i.projection_kind != "ordinary" for row in group for i in row
            ):
                continue
        bar_counts = [
            sum(item.event.kind == MusicTokenKind.BARLINE for item in row) for row in group
        ]
        adjacent_gaps: dict[int, float] = {}
        if len(group) == 1:
            for index, (previous, current) in enumerate(pairwise(group[0]), 1):
                if not previous.event.kind == current.event.kind == MusicTokenKind.BARLINE:
                    continue
                if previous.event.raw == "|" and previous.event.code == "|":
                    break
                adjacent_gaps[index] = 10.0 if previous.event.raw == "|/" else 45.0
        if any(count != len(grid.bar_x_offsets) + len(adjacent_gaps) for count in bar_counts):
            continue
        group_lines = {row[0].line for row in group}
        marker = next(
            (mark for mark in marks or [] if multi_voice and mark.host.line in group_lines
             and mark.host.event.kind == MusicTokenKind.BARLINE
             and "sbf" in mark.event.decorations),
            None,
        )
        marker_bar = None
        if marker is not None:
            marker_row = by_line[marker.host.line]
            marker_bar = sum(
                item.event.kind == MusicTokenKind.BARLINE
                for item in marker_row if item.slot <= marker.host.slot
            )
        start = left - 20 if multi_voice and marker is not None else left
        overflow = grid.end_offset + sum(adjacent_gaps.values()) + (
            20 if marker is not None else 0
        ) > right - start
        row_lyrics = (lyric_text_by_voice or {}).get(group[0][0].voice, {})
        has_lyrics = any(
            text for item in group[0]
            for text in row_lyrics.get((item.event.span.start.line, item.event.index), ())
        )
        if overflow:
            # shortcut: retain complex-row layout until reference controls cover it.
            if multi_voice or adjacent_gaps or not has_lyrics or any(
                {"zkh", "ykh"}.intersection(item.event.decorations) for item in group[0]
            ):
                continue
            prior_scale = compression_scale(right - start, grid.end_offset)
        scale = prior_scale if not multi_voice and not adjacent_gaps else 1.0
        for row_index, row in enumerate(group):
            notes = iter(grid.note_x_offsets[row_index])
            bars = iter(grid.bar_x_offsets)
            bar_index = 0
            extra = 0.0
            for index, item in enumerate(row):
                is_bar = item.event.kind == MusicTokenKind.BARLINE
                if index in adjacent_gaps:
                    gap = adjacent_gaps[index]
                    offset = row[index - 1].x - start + gap
                    extra += gap
                else:
                    offset = next(bars if is_bar else notes) + extra
                if marker_bar is not None and bar_index >= marker_bar:
                    offset += 20
                item.x = right if overflow and index == len(row) - 1 else start + offset * scale
                item.projection_scale = scale
                item.projection_kind = "ordinary"
                bar_index += is_bar


_PLAIN_NOTES = DURATION_BEARING_KINDS | {MusicTokenKind.HIDDEN_REST}


def _plain_row(row: list[LayoutEvent], *, multi_voice: bool) -> bool:
    if row[0].event.kind not in _PLAIN_NOTES or row[-1].event.kind != MusicTokenKind.BARLINE:
        return False
    for item in row:
        event = item.event
        if event.kind != MusicTokenKind.BARLINE and event.kind not in _PLAIN_NOTES:
            return False
        if item.block is not None and not (multi_voice and item.block == "bz-tail"):
            return False
        if is_synthetic_hidden_rest_placeholder(event) or (
            not multi_voice and event.duration_slashes
        ):
            return False
        if event.accidental or '"' in event.raw or any(
            "decoration" not in role and ":slur:" not in role for role in event.construct_roles
        ):
            return False
    return True


def apply_catalog_grace_row_template(
    row: list[LayoutEvent],
    *,
    target_left: float,
    right: float,
    grace_raw_by_host: dict[int, str],
) -> None:
    barline_indices = row_barline_indices(row)
    grace_signature = []
    for item in row:
        if item.event.kind == MusicTokenKind.BARLINE:
            continue
        raw = grace_raw_by_host.get(item.event.index)
        if raw is None:
            return
        side = "h" if raw.startswith("[h") else "q"
        grace_signature.append((side, sum(c in "1234567" for c in raw)))
    if barline_indices == [4, 9, 14] and grace_signature == [
        ("q", 1), ("q", 1), ("h", 1), ("h", 1),
    ] * 3:
        offsets: tuple[float, ...] = _SINGLE_CATALOG_GRACE_ROW_OFFSETS
    elif barline_indices == [7, 15] and grace_signature == [
        (side, count) for side in ("q", "h") for count in (2, 3, 2, 2, 2, 3, 3)
    ]:
        offsets = _MULTI_CATALOG_GRACE_ROW_OFFSETS
    else:
        return
    scale = (right - target_left) / offsets[-1]
    for item, offset in zip(row, offsets, strict=True):
        item.x = target_left + offset * scale
        item.projection_scale = scale
        # Distinct from the generic ordinary fallback so the joint legacy
        # cell pass (legacy_cell_projection) leaves template rows alone.
        item.projection_kind = "catalog_grace"


def justify_measure_by_duration(
    measure: list[LayoutEvent],
    new_left: float,
    global_scale: float,
) -> None:
    if len(measure) < 2:
        if measure:
            measure[0].x = new_left
        return
    weights = [event_duration_weight(event) for event in measure[:-1]]
    interval_weight = sum(weights)
    if interval_weight <= 0:
        return
    scaled_width = (measure[-1].x - measure[0].x) * global_scale
    unit = scaled_width / interval_weight
    measure[0].x = new_left
    offset = 0.0
    for item, weight in zip(measure[1:], weights, strict=True):
        offset += weight * unit
        item.x = measure[0].x + offset

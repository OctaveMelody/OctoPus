"""Locate main note digits and barlines in raster Jianpu pages."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from functools import cache
from math import ceil, floor
from pathlib import Path
from statistics import linear_regression, median
from typing import NamedTuple, cast

from PIL import Image

from . import raster
from .accompaniment import bracketed_row_centers, compact_accompaniment_owner
from .components import Box, Component, connected_components, normalize_recognition_contrast
from .decorations import attached_mordents, row_hairpins, symbol_decorations
from .glyphs import (
    MAX_DIGIT_HEIGHT,
    MIN_DIGIT_VECTOR_SUPPORT,
    MIN_NOTE_DIGIT_HEIGHT,
    MIN_PAGE_DIGIT_SUPPORT,
    DigitMatch,
    classify_accidental,
    classify_digit,
    classify_mordent,
    digit_shape_similarity,
    match_ambiguous_page_digit,
    match_page_digit,
    ocr_digit_has_page_conflict,
    page_digit_templates,
    supported_digit_shapes,
)
from .headers import printed_key_component_span
from .marks import (
    has_parallel_duration_tiers,
    has_shared_duration_tiers,
    lower_dot_below_double_beam,
    note_modifiers,
    recover_faint_duration_tier,
    row_parentheses,
    row_sustains,
)
from .observations import BzOverlay, MusicRow, Note, PageObservation
from .ornaments import EndingSegment, row_endings, row_graces, voice_components
from .pitch_marks import MarkRejection, PitchMarkCandidate
from .raster import read_page as _read_page
from .raster import score_components as _score_components
from .raster import vertical_bend
from .slurs import curve_core_parts, ending_box_curve, row_slurs
from .text import image_digit, music_characters, page_digit_ocr_cache
from .tuplets import row_tuplets
from .voices import (
    VoiceGroup,
    dsb_brace_candidate,
    recognize_dsb_overlays,
    recognize_voice_groups,
)

MIN_WORKING_GLYPH_HEIGHT = 24
# Leave room below the classifier gate for resize and component-boundary variation.
MAX_WORKING_GLYPH_HEIGHT = MAX_DIGIT_HEIGHT - 2
MAX_WORKING_REDUCTION = 4
MIN_OVERSIZED_ROW_GLYPHS = 3


@dataclass(frozen=True, slots=True)
class _PreparedImage:
    """Keep source pixels and the normalized recognition frames distinct."""

    source_gray: Image.Image
    recognition_gray: Image.Image
    source_components: list[Component]
    working_gray: Image.Image
    working_components: list[Component]
    working_excluded: tuple[Box, ...]
    transform: _CoordinateTransform


@dataclass(frozen=True, slots=True)
class _CoordinateTransform:
    """Map half-open boxes between source and the actual resized working raster."""

    source_size: tuple[int, int]
    working_size: tuple[int, int]

    @property
    def scale_x(self) -> float:
        return self.working_size[0] / self.source_size[0]

    @property
    def scale_y(self) -> float:
        return self.working_size[1] / self.source_size[1]

    @property
    def is_identity(self) -> bool:
        return self.source_size == self.working_size

    def to_source_x(self, x: float) -> int:
        return round(x / self.scale_x)

    def to_source_y(self, y: float) -> int:
        return round(y / self.scale_y)

    def to_source_float_x(self, x: float) -> float:
        return x / self.scale_x

    def to_source_float_y(self, y: float) -> float:
        return y / self.scale_y

    def to_source_box(self, box: Box) -> Box:
        return (
            floor(box[0] / self.scale_x), floor(box[1] / self.scale_y),
            ceil(box[2] / self.scale_x), ceil(box[3] / self.scale_y),
        )

    def to_working_box(self, box: Box) -> Box:
        return (
            floor(box[0] * self.scale_x), floor(box[1] * self.scale_y),
            ceil(box[2] * self.scale_x), ceil(box[3] * self.scale_y),
        )

    def to_working_height(self, height: int | float) -> int:
        return round(height * self.scale_y)


class _DigitPartition(NamedTuple):
    minimum_similarity: float
    total_similarity: float
    separation_score: int
    cuts: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _PageDigitPath:
    sequence: int
    minimum_similarity: float
    total_similarity: float
    previous: _PageDigitPath | None
    piece: tuple[Component, DigitMatch] | None


def _qr_regions(gray: Image.Image) -> tuple[Box, ...]:
    """Locate a non-score QR panel using the OCR extra's existing OpenCV dependency."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return ()
    # shortcut: reads one QR panel per page, use decodeMulti for multi-panel pages.
    detector = cv2.QRCodeDetector()
    payload, corners, _ = detector.detectAndDecode(np.asarray(gray))
    scale = 1
    if not payload and gray.width * gray.height * 4 <= raster.MAX_PAGE_PIXELS:
        # Low-resolution QR modules need crisp enlargement, just like small score digits.
        enlarged = gray.resize((gray.width * 2, gray.height * 2), Image.Resampling.NEAREST)
        payload, corners, _ = detector.detectAndDecode(np.asarray(enlarged))
        scale = 2
    if not payload or corners is None:
        return ()
    points = corners.reshape(-1, 2) / scale
    return ((
        max(0, floor(float(points[:, 0].min()))),
        max(0, floor(float(points[:, 1].min()))),
        min(gray.width, ceil(float(points[:, 0].max())) + 1),
        min(gray.height, ceil(float(points[:, 1].max())) + 1),
    ),)


def _has_supported_digit_row(gray: Image.Image, components: list[Component]) -> bool:
    candidates = [
        (component, match)
        for component in components
        if (match := classify_digit(gray, component, allow_ocr=False)) is not None
    ]
    if not candidates:
        return False
    height = round(median(component.height for component, _ in candidates))
    for group in _groups(candidates, height):
        if (len(group) < 3
                or max(component.box[2] for component, _ in group)
                - min(component.box[0] for component, _ in group) < gray.width * 0.12):
            continue
        return True
    return False


def _oversized_glyph_height(components: list[Component], width: int) -> int | None:
    glyphs = [
        component for component in components
        if component.height > MAX_DIGIT_HEIGHT
        and component.height * 0.2 <= component.width <= component.height
        and component.area >= component.height
    ]
    if not glyphs:
        return None
    heights = Counter(round(component.height / 3) * 3 for component in glyphs)
    glyph_height, _ = heights.most_common(1)[0]
    matching = [
        component for component in glyphs
        if abs(component.height - glyph_height) <= max(3, glyph_height * 0.12)
    ]
    groups: list[list[Component]] = []
    for component in sorted(matching, key=lambda item: item.box[3]):
        if groups and component.box[3] - groups[-1][0].box[3] <= max(7, glyph_height * 0.75):
            groups[-1].append(component)
        else:
            groups.append([component])
    for group in groups:
        if (len(group) < MIN_OVERSIZED_ROW_GLYPHS
                or max(component.box[2] for component in group)
                - min(component.box[0] for component in group) < width * 0.12):
            continue
        return glyph_height
    return None


def _working_scale(components: list[Component], width: int, height: int,
                   gray: Image.Image) -> float:
    shapes = Counter(
        component.height for component in components
        if 8 <= component.height <= MAX_DIGIT_HEIGHT
        and component.height * 0.2 <= component.width <= component.height
        and component.area >= max(18, component.height)
    )
    if shapes:
        glyph_height, count = shapes.most_common(1)[0]
        if count >= 12 and glyph_height < MIN_NOTE_DIGIT_HEIGHT:
            scale = min(4, ceil(MIN_WORKING_GLYPH_HEIGHT / glyph_height))
            while width * height * scale * scale > raster.MAX_PAGE_PIXELS:
                scale -= 1
            if scale > 1:
                return float(scale)
    oversized_height = _oversized_glyph_height(components, width)
    if oversized_height is None:
        return 1.0
    if _has_supported_digit_row(gray, components):
        return 1.0
    return max(1 / MAX_WORKING_REDUCTION, MAX_WORKING_GLYPH_HEIGHT / oversized_height)


def _observe(observed: list[PitchMarkCandidate], sign: Component, stage: MarkRejection,
             **features: object) -> None:
    """Record one rejected pitch-mark candidate (plan §6 step 1); observation only."""
    observed.append(PitchMarkCandidate(
        sign.box, "accidental", stage, -1,
        ",".join(f"{key}={value}" for key, value in features.items() if value is not None),
    ))


def _source_row(row: MusicRow, transform: _CoordinateTransform) -> MusicRow:
    return replace(
        row,
        notes=tuple(
            replace(note, box=transform.to_source_box(note.box)) for note in row.notes
        ),
        barlines=tuple(transform.to_source_x(x) for x in row.barlines),
        box=transform.to_source_box(row.box),
        unresolved_marks=tuple(
            transform.to_source_box(box) for box in row.unresolved_marks
        ),
        pitch_mark_regions=tuple(
            transform.to_source_box(box) for box in row.pitch_mark_regions
        ),
        graces=tuple(
            replace(group, box=transform.to_source_box(group.box)) for group in row.graces
        ),
        endings=tuple(
            replace(frame, box=transform.to_source_box(frame.box)) for frame in row.endings
        ),
        pitch_mark_candidates=tuple(
            replace(candidate, box=transform.to_source_box(candidate.box))
            for candidate in row.pitch_mark_candidates
        ),
    )


def _source_coordinates(page: PageObservation,
                        transform: _CoordinateTransform) -> PageObservation:
    if transform.is_identity:
        return page
    return replace(
        page, width=transform.source_size[0], height=transform.source_size[1],
        rows=tuple(_source_row(row, transform) for row in page.rows),
        voice_groups=tuple(
            replace(group, box=transform.to_source_box(group.box))
            for group in page.voice_groups
        ),
        dsb_overlays=tuple(
            replace(
                overlay, box=transform.to_source_box(overlay.box),
                closing_x=transform.to_source_x(overlay.closing_x)
                if overlay.closing_x is not None else None,
            )
            for overlay in page.dsb_overlays
        ),
        bz_overlays=tuple(
            replace(overlay, row=_source_row(overlay.row, transform))
            for overlay in page.bz_overlays
        ),
        unresolved_braces=tuple(
            transform.to_source_box(box) for box in page.unresolved_braces
        ),
        excluded_regions=tuple(
            transform.to_source_box(box) for box in page.excluded_regions
        ),
    )


def _short_measure_bars(
    bars: list[Component], components: list[Component], height: int, gray: Image.Image,
) -> frozenset[Component]:
    """Find repeated, baseline-aligned strokes on scores with compact measure bars."""
    if not height:
        return frozenset()
    strokes = []
    for bar in bars:
        if not (height * 1.05 <= bar.height <= height * 1.35
                and bar.width <= bar.height * 0.20):
            continue
        bend = vertical_bend(bar, gray)
        if bend is not None and abs(bend) <= max(1, bar.width * 0.2):
            strokes.append(bar)
    rows: list[list[Component]] = []
    for bar in sorted(strokes, key=lambda item: item.center_y):
        if not rows or bar.center_y - rows[-1][0].center_y > height * 0.4:
            rows.append([])
        rows[-1].append(bar)
    supported = set()
    for row in rows:
        boundaries = sorted(row, key=lambda bar: bar.box[0])
        spaced: list[Component] = []
        for bar in boundaries:
            if not spaced or bar.box[0] - spaced[-1].box[0] >= height * 3:
                spaced.append(bar)
        if len(spaced) < 3 or spaced[-1].box[0] - spaced[0].box[0] < gray.width * 0.3:
            continue
        # Require note-sized ink in multiple intervening measures. A row of thin
        # strokes on its own provides no evidence for running the digit recognizer.
        centers = [
            (c.box[0] + c.box[2]) / 2 for c in components
            if abs(c.center_y - row[0].center_y) <= height * 0.4
            and abs(c.height - height) <= height * 0.15
            and height * 0.2 <= c.width <= height
        ]
        if sum(any(left.box[2] < x < right.box[0] for x in centers)
               for left, right in zip(spaced, spaced[1:], strict=False)) >= 2:
            supported.update(boundaries)
    return frozenset(supported)


def _faint_supported_barlines(
    gray: Image.Image, components: list[Component],
    candidates: list[tuple[Component, DigitMatch]], height: int,
    existing_bars: list[Component],
) -> frozenset[Component]:
    """Use repeated faint bars and intervening note ink to support a fallback-only row."""
    if not height:
        return frozenset()
    pixels = gray.load()
    assert pixels is not None
    main = [(component, match) for component, match in candidates
            if abs(component.height - height) <= max(3, height * 0.12)]
    recovered: set[Component] = set()
    for group in _groups(main, height):
        left = min(component.box[0] for component, _ in group)
        right = max(component.box[2] for component, _ in group)
        if (len(group) < 5 or not all(match[2] for _, match in group)
                or right - left < gray.width * 0.3):
            continue
        center_y = median(component.center_y for component, _ in group)
        if any(_barline(bar, center_y, height, gray) for bar in existing_bars):
            continue
        top = max(0, round(center_y - height * 0.95))
        bottom = min(gray.height, round(center_y + height * 0.95))
        columns = [x for x in range(max(0, left - height * 2), min(gray.width, right + height * 2))
                   if sum(cast(int, pixels[x, y]) < 220 for y in range(top, bottom))
                   >= (bottom - top) * 0.8]
        runs: list[list[int]] = []
        for x in columns:
            if runs and x == runs[-1][-1] + 1:
                runs[-1].append(x)
            else:
                runs.append([x])
        bars: list[Component] = []
        for run in runs:
            if (len(run) > height * 0.4
                    or bars and run[0] - bars[-1].box[0] < height * 3):
                continue
            area = sum(cast(int, pixels[x, y]) < 220 for x in run for y in range(top, bottom))
            bars.append(Component((run[0], top, run[-1] + 1, bottom), area))
        if len(bars) < 3 or bars[-1].box[0] - bars[0].box[0] < gray.width * 0.3:
            continue
        centers = [(component.box[0] + component.box[2]) / 2 for component in components
                   if abs(component.center_y - center_y) <= height * 0.4
                   and abs(component.height - height) <= height * 0.2
                   and height * 0.2 <= component.width <= height]
        measures = sum(any(a.box[2] < x < b.box[0] for x in centers)
                       for a, b in zip(bars, bars[1:], strict=False))
        if measures >= 2:
            recovered.update(bars)
    return frozenset(recovered)


def _barline(
    component: Component, row_y: float, digit_height: int, gray: Image.Image,
    *, shared: bool = False, short_bars: frozenset[Component] = frozenset(),
) -> bool:
    if component in short_bars and abs(component.center_y - row_y) <= digit_height * 0.4:
        return True
    if not (
        component.width <= max(3, component.height * 0.22)
        and digit_height * 1.25 <= component.height <= digit_height * 5.2
        and (
            abs(component.center_y - row_y) <= digit_height * 0.8
            or component.height > digit_height * 3
            and component.box[1] < row_y < component.box[3]
            and component.box[3] - row_y <= digit_height * 1.4
            or shared and component.box[1] < row_y < component.box[3]
            and row_y - component.box[1] <= digit_height * 1.7
        )
    ):
        return False
    bend = vertical_bend(component, gray)
    return bend is not None and abs(bend) <= max(1, component.width * 0.2)


def _short_row_barlines(
    gray: Image.Image, notes: tuple[Box, ...], components: list[Component], bars: list[int],
) -> set[Component]:
    """Keep short, solid strokes when an established row supplies their scale."""
    if len(notes) < 8 or len(bars) < 2:
        return set()
    height = median(box[3] - box[1] for box in notes)
    result = set()
    for stroke in components:
        left, top, right, bottom = stroke.box
        if (not height * 0.8 <= stroke.height < height * 1.25
                or stroke.width > height * 0.2
                or stroke.area < stroke.height * stroke.width * 0.43
                or not notes[0][0] < left < notes[-1][2] + height
                or any(abs(x - left) < height * 0.45 for x in bars)
                or any(left < box[2] + height * 0.15 and box[0] - height * 0.15 < right
                       for box in notes)):
            continue
        local = sorted(notes, key=lambda box: abs(box[0] + box[2] - left - right))[:4]
        upper = median(box[1] for box in local)
        lower = median(box[3] for box in local)
        if not (upper - height * 0.3 <= top <= upper + height * 0.18
                and lower - height * 0.25 <= bottom <= lower + height * 0.25):
            continue
        bend = vertical_bend(stroke, gray)
        if bend is not None and abs(bend) <= max(1, stroke.width * 0.2):
            result.add(stroke)
    return result


def _fragmented_vertical_barlines(
    components: list[Component], digit_height: int, gray: Image.Image,
) -> list[Component]:
    """Reconnect thin barline fragments split by scan noise or JPEG artifacts."""
    x_tolerance = max(2, round(digit_height * 0.08))
    gap_tolerance = max(2, round(digit_height * 0.18))
    fragments = sorted(
        (
            component for component in components
            if 1 <= component.height < digit_height * 1.25
            and component.width <= max(3, round(digit_height * 0.15))
            and component.width <= max(2, component.height * 0.75)
        ),
        key=lambda component: (
            (component.box[0] + component.box[2]) / 2, component.box[1],
        ),
    )
    columns: list[list[Component]] = []
    for component in fragments:
        center_x = (component.box[0] + component.box[2]) / 2
        if (
            not columns
            or center_x - (columns[-1][0].box[0] + columns[-1][0].box[2]) / 2
            > x_tolerance
        ):
            columns.append([component])
        else:
            columns[-1].append(component)

    recovered = []
    for column in columns:
        run: list[Component] = []
        run_bottom = 0
        run_center_x = 0.0
        for component in sorted(column, key=lambda item: item.box[1]):
            center_x = (component.box[0] + component.box[2]) / 2
            if run and (
                component.box[1] - run_bottom <= gap_tolerance
                and abs(center_x - run_center_x / len(run)) <= x_tolerance
            ):
                run.append(component)
                run_bottom = max(run_bottom, component.box[3])
                run_center_x += center_x
            else:
                if run:
                    candidate = _barline_from_fragments(run, digit_height, gray)
                    if candidate is not None:
                        recovered.append(candidate)
                run = [component]
                run_bottom = component.box[3]
                run_center_x = center_x
        if run:
            candidate = _barline_from_fragments(run, digit_height, gray)
            if candidate is not None:
                recovered.append(candidate)
    return recovered


def _barline_from_fragments(
    run: list[Component], digit_height: int, gray: Image.Image,
) -> Component | None:
    if len(run) < 3:
        return None
    box = (
        min(component.box[0] for component in run),
        min(component.box[1] for component in run),
        max(component.box[2] for component in run),
        max(component.box[3] for component in run),
    )
    candidate = Component(box, sum(component.area for component in run))
    if not (
        digit_height * 1.25 <= candidate.height <= digit_height * 5.2
        and candidate.width <= max(3, round(digit_height * 0.22))
        and candidate.area >= candidate.height * 0.3
    ):
        return None
    bend = vertical_bend(candidate, gray)
    if bend is not None and abs(bend) <= max(1, candidate.width * 0.2):
        return candidate
    return None


def _recover_shared_barlines(
    rows: list[MusicRow], gray: Image.Image, height: int,
) -> list[MusicRow]:
    """Verify peer measure positions locally when curves join a bar to other ink."""
    result = []
    radius = max(3, round(height * 0.3))
    for row in rows:
        bars = list(row.barlines)
        sustains = row_sustains(tuple(note.box for note in row.notes), row.unresolved_marks)
        right = max((row.box[2], *(box[2] for box in sustains))) + height * 2
        peers = sorted({x for peer in rows if abs(peer.box[1] - row.box[1]) <= height * 10
                        for x in peer.barlines if row.box[0] < x < right})
        for x in peers:
            top = max(0, row.box[1] - round(height * 0.4))
            bottom = min(gray.height, row.box[3] + round(height * 0.4))
            left = max(0, x - radius)
            strip = gray.crop((left, top, min(gray.width, x + radius + 1), bottom))
            # Column support separates double strokes even when scan bridges join
            # them; faint side pixels also preserve a slightly tilted single bar.
            pixels = strip.load()
            assert pixels is not None
            columns = [column for column in range(strip.width) if sum(
                cast(int, pixels[column, y]) < 200 for y in range(strip.height)
            ) >= strip.height * 0.8]
            bands: list[list[int]] = []
            for column in columns:
                if bands and column == bands[-1][-1] + 1:
                    bands[-1].append(column)
                else:
                    bands.append([column])
            for band in bands:
                if band[0] == 0 or band[-1] == strip.width - 1:
                    continue
                box = (left + band[0], top, left + band[-1] + 1, bottom)
                area = sum(cast(int, pixels[x, y]) < 160
                           for x in band for y in range(strip.height))
                candidate = Component(box, area)
                if area < height * 0.8:
                    continue
                if _barline(candidate, (row.box[1] + row.box[3]) / 2, height, gray):
                    center = round((box[0] + box[2]) / 2)
                    if not any(abs(center - bar) <= max(2, height * 0.25) for bar in bars):
                        bars.append(center)
        result.append(replace(row, barlines=tuple(sorted(bars))))
    return result


def _matched_barline_positions(
    positions: tuple[int, ...], reference: tuple[int, ...], tolerance: int,
) -> tuple[int, ...]:
    """Match nearby bar columns one-to-one, preserving double-bar structure."""
    remaining = sorted(reference)
    matched = []
    for position in sorted(positions):
        if not remaining:
            break
        nearest = min(range(len(remaining)), key=lambda index: abs(remaining[index] - position))
        if abs(remaining[nearest] - position) <= tolerance:
            matched.append(position)
            remaining.pop(nearest)
    return tuple(matched)


def _shared_barline_support(
    row: MusicRow,
    peers: list[MusicRow],
    possible_bars: list[Component],
    digit_height: int,
    gray: Image.Image,
) -> tuple[int, ...]:
    """Return shared bars corroborated by a nearby row with ordinary bar evidence."""
    row_y = median((note.box[1] + note.box[3]) / 2 for note in row.notes)
    shared_positions = tuple(sorted({
        bar.box[0]
        for bar in possible_bars
        if row.box[0] - digit_height <= bar.box[0] <= row.box[2] + digit_height * 4
        and _barline(bar, row_y, digit_height, gray, shared=True)
    }))
    if len(shared_positions) < 3:
        return ()

    tolerance = max(2, round(digit_height * 0.25))
    supported = []
    for peer in peers:
        if not peer.barlines or not peer.notes:
            continue
        peer_y = median((note.box[1] + note.box[3]) / 2 for note in peer.notes)
        if abs(peer_y - row_y) > digit_height * 3.25:
            continue
        matches = _matched_barline_positions(shared_positions, peer.barlines, tolerance)
        denominator = min(len(shared_positions), len(peer.barlines))
        required = max(3, ceil(denominator * 0.6))
        if len(matches) >= required:
            supported.append((len(matches), -abs(peer_y - row_y), matches))
    return max(supported)[2] if supported else ()


def _aligned_onset_count(first: MusicRow, second: MusicRow, tolerance: int) -> int:
    first_x = sorted(round((note.box[0] + note.box[2]) / 2) for note in first.notes)
    second_x = sorted(round((note.box[0] + note.box[2]) / 2) for note in second.notes)
    first_index = second_index = matches = 0
    while first_index < len(first_x) and second_index < len(second_x):
        delta = first_x[first_index] - second_x[second_index]
        if abs(delta) <= tolerance:
            matches += 1
            first_index += 1
            second_index += 1
        elif delta < 0:
            first_index += 1
        else:
            second_index += 1
    return matches


def _repeated_aligned_voice_groups(
    rows: tuple[MusicRow, ...], digit_height: int,
) -> tuple[VoiceGroup, ...]:
    """Infer unbraced voices only from repeated, aligned multirow system geometry."""
    if len(rows) < 6 or digit_height <= 0 or any(
        not row.notes or len(row.barlines) < 3 for row in rows
    ):
        return ()

    bar_reference = max(rows, key=lambda row: len(row.barlines)).barlines
    bar_tolerance = max(2, round(digit_height * 0.25))
    for row in rows:
        shared_bars = _matched_barline_positions(row.barlines, bar_reference, bar_tolerance)
        required = max(3, ceil(min(len(row.barlines), len(bar_reference)) * 0.75))
        if len(shared_bars) < required:
            return ()

    onset_reference = min(rows, key=lambda row: len(row.notes))
    onset_tolerance = max(2, round(digit_height * 0.16))
    for row in rows:
        shared_onsets = _aligned_onset_count(row, onset_reference, onset_tolerance)
        required = max(4, ceil(min(len(row.notes), len(onset_reference.notes)) * 0.65))
        if shared_onsets < required:
            return ()

    row_centers = tuple(median((note.box[1] + note.box[3]) / 2 for note in row.notes)
                        for row in rows)
    for block_size in range(len(rows) // 2, 2, -1):
        if len(rows) % block_size:
            continue
        block_count = len(rows) // block_size
        if block_count < 2:
            continue
        reference_gaps = tuple(
            row_centers[index + 1] - row_centers[index]
            for index in range(block_size - 1)
        )
        if any(gap <= 0 or gap > digit_height * 5.5 for gap in reference_gaps):
            continue
        matched_layout = True
        for block_index in range(1, block_count):
            start = block_index * block_size
            gaps = tuple(
                row_centers[start + index + 1] - row_centers[start + index]
                for index in range(block_size - 1)
            )
            if any(abs(gap - reference) > max(2, digit_height * 0.4)
                   for gap, reference in zip(gaps, reference_gaps, strict=True)):
                matched_layout = False
                break
        if not matched_layout:
            continue

        # Without a visible break between blocks, equally spaced melody lines
        # are just as plausible as simultaneous voices. Leave them independent.
        internal_gaps = [
            row_centers[start + offset + 1] - row_centers[start + offset]
            for start in range(0, len(rows), block_size)
            for offset in range(block_size - 1)
        ]
        boundary_gaps = [
            row_centers[start] - row_centers[start - 1]
            for start in range(block_size, len(rows), block_size)
        ]
        if any(gap <= median(internal_gaps) + digit_height * 0.5 for gap in boundary_gaps):
            continue

        groups = []
        for block_index in range(block_count):
            start = block_index * block_size
            members = tuple(range(start, start + block_size))
            block_rows = tuple(rows[index] for index in members)
            box = (
                min(row.box[0] for row in block_rows),
                min(row.box[1] for row in block_rows),
                max(row.box[2] for row in block_rows),
                max(row.box[3] for row in block_rows),
            )
            groups.append(VoiceGroup(members, box))
        return tuple(groups)
    return ()


def _distinct_glyph_candidates(
    pairs: list[tuple[Component, DigitMatch]],
) -> list[tuple[Component, DigitMatch]]:
    """Keep one reading per printed glyph.

    Recovery passes propose components for the same printed digit independently and the row is the
    first place that sees all of them together. One printed glyph sings one note, so the first
    reading is kept: that is the reading the row was grouped from, which lets a recovery fill an
    empty slot without letting it overrule an established note.
    """
    distinct: dict[Box, tuple[Component, DigitMatch]] = {}
    for pair in pairs:
        distinct.setdefault(pair[0].box, pair)
    return list(distinct.values())


def _music_row(
    group: list[tuple[Component, DigitMatch]],
    components: list[Component], digit_height: int, gray: Image.Image,
    *, joined_underlines: bool = False,
    accompaniment: bool = False,
    barline_candidates: list[Component] | None = None,
    shared_barline_positions: tuple[int, ...] = (),
    short_bars: frozenset[Component] = frozenset(),
    recover_short_joined: bool = False,
    shared_beams: dict[Box, Box] | None = None,
) -> MusicRow:
    group.sort(key=lambda pair: pair[0].box[0])
    group[:] = _distinct_glyph_candidates(group)
    row_y = sum(component.center_y for component, _ in group) / len(group)
    bar_height = max(digit_height, round(median(component.height for component, _ in group)))

    def is_bar(component: Component) -> bool:
        # A system brace can be as tall as an extended accompaniment bar, but
        # stands to the left of every note. Ordinary leading measure bars remain.
        if component.height > bar_height * 3 and component.box[2] < group[0][0].box[0]:
            return False
        tolerance = max(2, round(digit_height * 0.25))
        shared = accompaniment or any(
            abs(component.box[0] - x) <= tolerance for x in shared_barline_positions
        )
        return _barline(component, row_y, bar_height, gray, shared=shared, short_bars=short_bars)

    nearby = [
        component for component in components
        if abs(component.center_y - row_y) <= digit_height * 1.2
        or is_bar(component)
    ]
    modifier_components = [
        component for component in components
        if abs(component.center_y - row_y) <= digit_height * 1.6
    ]
    bars = sorted({
        component.box[0]
        for component in (*nearby, *(barline_candidates or ()))
        if is_bar(component)
    })
    short_row_bars = _short_row_barlines(
        gray, tuple(component.box for component, _ in group), nearby, bars,
    )
    if short_row_bars:
        bars = sorted({*bars, *(component.box[0] for component in short_row_bars)})
    notes = []
    note_boxes = {component.box for component, _ in group}
    used_marks: set[Box] = set()
    # Observation only (plan §6 step 1): every pitch-mark candidate a rule below rejects.
    mark_candidates: list[PitchMarkCandidate] = []
    # Plan §6 step 5: a plausible octave dot the rules refuse must be located, not silently dropped.
    # These boxes change no emitted mark; they become `low_pitch_mark_confidence` review findings.
    plausible_marks: list[Box] = []
    for index, (component, match) in enumerate(group):
        right_limit = min(
            ([group[index + 1][0].box[0]] if index + 1 < len(group) else [])
            + [x for x in bars if x > component.box[2]],
            default=None,
        )
        observed: list[PitchMarkCandidate] = []
        pending: list[Box] = []
        octave, slashes, dots, marks = note_modifiers(
            component.box, modifier_components, digit_height,
            gray if joined_underlines else None, right_limit,
            duration_gray=gray, barlines=tuple(bars), observe=observed, unresolved=pending,
            digit_boxes=tuple(item[0].box for item in group),
            allow_short_joined=recover_short_joined,
            owned_shared_beam=(shared_beams.get(component.box)
                               if shared_beams is not None else None),
        )
        plausible_marks.extend(pending)

        signs: list[tuple[Component, str]] = []
        for sign in modifier_components:
            if sign in short_row_bars:
                continue
            gap = component.box[0] - sign.box[2]
            if (sign.box in note_boxes
                    or not digit_height * 0.55 <= sign.height <= digit_height * 1.3
                    or sign.width > digit_height * 0.6
                    or not 0 <= gap <= digit_height * 0.6):
                # Only report a component that really stands to the left of this digit: otherwise
                # the dump measures the whole system instead of the accidental rule.
                if (sign.box not in note_boxes and -digit_height * 0.2 <= gap <= digit_height * 1.5
                        and abs(sign.center_y - component.center_y) <= digit_height * 1.2):
                    _observe(observed, sign, MarkRejection.ACCIDENTAL_SIZE, h=sign.height,
                             w=sign.width, dh=digit_height, gap=gap)
                continue
            accidental = classify_accidental(gray, sign)
            vertical_tolerance = digit_height * (0.85 if accidental == "$" else 0.5)
            if accidental is None:
                _observe(observed, sign, MarkRejection.ACCIDENTAL_UNCLASSIFIED, h=sign.height,
                         w=sign.width, gap=gap)
            elif abs(sign.center_y - component.center_y) > vertical_tolerance:
                _observe(observed, sign, MarkRejection.ACCIDENTAL_VERTICAL_OFFSET,
                         found=accidental, dy=round(sign.center_y - component.center_y, 2),
                         tolerance=round(vertical_tolerance, 2))
            else:
                signs.append((sign, accidental))
        if len(signs) > 1:
            for sign, kind in signs:
                _observe(observed, sign, MarkRejection.ACCIDENTAL_AMBIGUOUS_MULTIPLE, found=kind,
                         candidates=len(signs), kinds="".join(seen for _, seen in signs))
        accidental = signs[0][1] if len(signs) == 1 else ""
        mordents = [
            mark for mark in nearby
            if digit_height * 0.35 <= mark.width <= digit_height * 1.3
            and digit_height * 0.08 <= mark.height <= digit_height * 0.5
            and 0 <= component.box[1] - mark.box[3] <= digit_height * 0.8
            and component.box[0] <= (mark.box[0] + mark.box[2]) / 2 <= component.box[2]
            and classify_mordent(gray, mark)
        ]
        decorations = ("sby",) if len(mordents) == 1 else ()
        notes.append(Note(
            match[0], component.box, match[1], octave, slashes, dots, accidental, decorations,
        ))
        if decorations:
            marks.add(mordents[0].box)
        if accidental:
            marks.add(signs[0][0].box)
        used_marks.update(marks)
        mark_candidates.extend(replace(candidate, note_index=len(notes) - 1)
                               for candidate in observed)
    unresolved = tuple(
        component.box for component in nearby
        if component.box not in note_boxes
        and component.box not in used_marks
        and component not in short_row_bars
        and not is_bar(component)
        and component.area >= 3
    )
    return MusicRow(
        tuple(notes), tuple(bars),
        (
            min(note.box[0] for note in notes),
            min(note.box[1] for note in notes),
            max(note.box[2] for note in notes),
            max(note.box[3] for note in notes),
        ),
        unresolved,
        pitch_mark_regions=tuple(plausible_marks),
        pitch_mark_candidates=tuple(mark_candidates),
    )


def _exclude_voice_label_notes(
    rows: list[MusicRow], voice_groups: tuple[VoiceGroup, ...],
) -> list[MusicRow]:
    """Drop note candidates left of a proven opening voice brace."""
    result = list(rows)
    for voice_group in voice_groups:
        for row_index in voice_group.rows:
            row = result[row_index]
            notes = tuple(
                note for note in row.notes
                if (note.box[0] + note.box[2]) / 2 >= voice_group.box[2]
            )
            if not notes or len(notes) == len(row.notes):
                continue
            result[row_index] = replace(
                row,
                notes=notes,
                box=(
                    min(note.box[0] for note in notes), min(note.box[1] for note in notes),
                    max(note.box[2] for note in notes), max(note.box[3] for note in notes),
                ),
            )
    return result


def _groups(
    candidates: list[tuple[Component, DigitMatch]], height: int,
) -> list[list[tuple[Component, DigitMatch]]]:
    groups: list[list[tuple[Component, DigitMatch]]] = []
    for candidate in sorted(candidates, key=lambda pair: pair[0].box[3]):
        if groups and candidate[0].box[3] - groups[-1][0][0].box[3] <= max(7, height * 0.75):
            groups[-1].append(candidate)
        else:
            groups.append([candidate])
    # A tilted scan may split one baseline into disjoint left/right fragments.
    # Merge only fragments explained by one shallow line, never stacked voices.
    merged: list[list[tuple[Component, DigitMatch]]] = []
    for group in groups:
        if merged:
            previous = merged[-1]
            left = max(min(item.box[0] for item, _ in previous),
                       min(item.box[0] for item, _ in group))
            right = min(max(item.box[2] for item, _ in previous),
                        max(item.box[2] for item, _ in group))
            combined = [*previous, *group]
            xs = [(item.box[0] + item.box[2]) / 2 for item, _ in combined]
            ys = [float(item.box[3]) for item, _ in combined]
            if (right <= left + height * 0.2 and left - right <= height * 8
                    and max(xs) - min(xs) >= height * 5):
                fit = linear_regression(xs, ys)
                residuals = [abs(y - (fit.slope * x + fit.intercept))
                             for x, y in zip(xs, ys, strict=True)]
                local_slopes = []
                for fragment in (previous, group):
                    local_xs = [(item.box[0] + item.box[2]) / 2 for item, _ in fragment]
                    if len(fragment) >= 3 and max(local_xs) - min(local_xs) >= height * 3:
                        local_slopes.append(linear_regression(
                            local_xs, [float(item.box[3]) for item, _ in fragment],
                        ).slope)
                tilted = any(abs(slope) >= 0.008 and slope * fit.slope > 0
                             and abs(slope - fit.slope) <= 0.012 for slope in local_slopes)
                if (tilted and abs(fit.slope) <= 0.055 and median(residuals) <= height * 0.2
                        and max(residuals) <= height * 0.5
                        and max(ys) - min(ys) <= height * 1.6):
                    previous.extend(group)
                    continue
        merged.append(group)
    return merged


def _split_page_digit_cluster(
    gray: Image.Image, component: Component, height: int,
    templates: tuple[tuple[str, int], ...],
    *, antialias: bool = False,
) -> list[tuple[Component, DigitMatch]]:
    """Split wide row ink only when page exemplars support one complete digit string."""
    left, upper, right, lower = component.box
    if component.width <= height or not templates:
        return []

    @cache
    def piece_at(start: int, end: int) -> tuple[Component, DigitMatch] | None:
        ink = gray.crop((start, upper, end, lower)).point(
            lambda value: 255 if value < 160 else 0,
        )
        box = ink.getbbox()
        if box is None:
            return None
        piece = Component(
            (start + box[0], upper + box[1], start + box[2], upper + box[3]),
            ink.histogram()[255],
        )
        if (not height * 0.2 <= piece.width <= height
                or abs(piece.height - height) > max(3, height * 0.12)):
            return None
        match = match_page_digit(
            gray, piece, templates, antialias=True,
        ) if antialias else match_page_digit(gray, piece, templates)
        if match is None or digit_shape_similarity(gray, piece, match[0]) < 0.6:
            return None
        return piece, match

    # Keep two distinct prefixes per endpoint: any common suffix preserves their
    # disagreement, while same-string seam variants retain only their best path.
    root = _PageDigitPath(0, 1.0, 0.0, None, None)
    states: dict[int, dict[int, _PageDigitPath]] = {left: {0: root}}
    sequences: dict[tuple[int, str], int] = {}
    next_sequence = 1
    for start in range(left, right):
        prefixes = states.get(start)
        if not prefixes:
            continue
        for end in range(start + 1, min(right, start + height) + 1):
            found = piece_at(start, end)
            if found is None:
                continue
            piece, match = found
            updated = states.setdefault(end, {})
            for prefix in prefixes.values():
                key = (prefix.sequence, match[0])
                sequence = sequences.get(key)
                if sequence is None:
                    if len(updated) >= 2:
                        continue
                    sequence = next_sequence
                    next_sequence += 1
                    sequences[key] = sequence
                if sequence not in updated and len(updated) >= 2:
                    continue
                candidate = _PageDigitPath(
                    sequence,
                    min(prefix.minimum_similarity, match[1]),
                    prefix.total_similarity + match[1],
                    prefix,
                    found,
                )
                previous = updated.get(sequence)
                if previous is None or (
                    candidate.minimum_similarity, candidate.total_similarity
                ) > (previous.minimum_similarity, previous.total_similarity):
                    updated[sequence] = candidate

    final = states.get(right, {})
    if len(final) != 1:
        return []
    path = next(iter(final.values()))
    pieces = []
    while path.previous is not None:
        assert path.piece is not None
        pieces.append(path.piece)
        path = path.previous
    pieces.reverse()
    if len(pieces) < 2 or sum(piece.area for piece, _ in pieces) != component.area:
        return []
    return pieces


def _split_digit_cluster(
    gray: Image.Image, component: Component,
    owned: list[tuple[str, float, float]], height: int,
) -> list[tuple[Component, DigitMatch]]:
    """Fit pixel-owned glyphs around OCR character centers; reject the entire bad partition."""
    left, upper, right, lower = component.box
    pixels = gray.load()
    assert pixels is not None
    if not owned or component.width > height and len(owned) < 2:
        return []
    seams = []
    for a, b in zip(owned, owned[1:], strict=False):
        cut_range = range(max(left + 1, ceil(a[2] + height * 0.15)),
                          min(right, floor(b[2] - height * 0.15) + 1))
        if not cut_range:
            break
        seams.append(cut_range)
    if len(seams) != len(owned) - 1:
        return []

    @cache
    def piece_at(digit: str, start: int, end: int) -> tuple[Component | None, float]:
        ink = gray.crop((start, upper, end, lower)).point(
            lambda value: 255 if value < 160 else 0,
        )
        box = ink.getbbox()
        if box is None:
            return None, 0.0
        piece = Component(
            (start + box[0], upper + box[1], start + box[2], upper + box[3]),
            ink.histogram()[255],
        )
        if (not height * 0.2 <= piece.width <= height
                or abs(piece.height - height) > max(3, height * 0.12)):
            return None, 0.0
        return piece, digit_shape_similarity(gray, piece, digit)

    # Keep only nondominated partial partitions. Each OCR character owns one
    # pixel slice; the page-font shape score validates the full partition.
    # This remains tractable for long connected runs without a fixed note-count cap.
    def retain(frontier: list[_DigitPartition], candidate: _DigitPartition) -> None:
        if any(
            old.minimum_similarity >= candidate.minimum_similarity
            and old.total_similarity >= candidate.total_similarity
            and old.separation_score >= candidate.separation_score
            for old in frontier
        ):
            return
        frontier[:] = [old for old in frontier if not (
            candidate.minimum_similarity >= old.minimum_similarity
            and candidate.total_similarity >= old.total_similarity
            and candidate.separation_score >= old.separation_score
        )]
        frontier.append(candidate)

    states: dict[int, list[_DigitPartition]] = {
        left: [_DigitPartition(1.0, 0.0, 0, ())],
    }
    for index, (digit, _, _) in enumerate(owned):
        final = index == len(owned) - 1
        ends = (right,) if final else seams[index]
        updated: dict[int, list[_DigitPartition]] = {}
        for start, frontier in states.items():
            for end in ends:
                if end <= start:
                    continue
                piece, similarity = piece_at(digit, start, end)
                if piece is None:
                    continue
                cut_score = 0 if final else -sum(
                    cast(int, pixels[end, y]) < 160 for y in range(upper, lower)
                )
                for state in frontier:
                    candidate = _DigitPartition(
                        min(state.minimum_similarity, similarity),
                        state.total_similarity + similarity,
                        state.separation_score + cut_score,
                        state.cuts if final else (*state.cuts, end),
                    )
                    retain(updated.setdefault(end, []), candidate)
        states = updated
        if not states:
            return []

    best = max(states.get(right, ()), key=lambda state: (
        state.minimum_similarity, state.total_similarity, state.separation_score,
    ), default=None)
    if best is None or best.minimum_similarity < 0.6:
        return []
    cuts = best.cuts
    bounds = (left, *cuts, right)
    pieces = []
    for (digit, score, _), start, end in zip(owned, bounds, bounds[1:], strict=False):
        piece, _ = piece_at(digit, start, end)
        assert piece is not None
        pieces.append((piece, (digit, score, True)))
    return pieces


def _beamed_digit_group(
    gray: Image.Image, component: Component, digit_height: int,
    templates: tuple[tuple[str, int], ...],
) -> tuple[list[tuple[Component, DigitMatch]], Component] | None:
    """Find a dense shared stripe and split only heads that can own that duration tier."""
    width, height = component.width, component.height
    if not (digit_height >= MIN_NOTE_DIGIT_HEIGHT
            and digit_height <= height <= digit_height * 1.6
            and height < width <= digit_height * 3.2):
        return None
    crop = gray.crop(component.box)
    pixels = crop.load()
    assert pixels is not None
    line_rows = 0
    for y in range(height - 1, -1, -1):
        if sum(cast(int, pixels[x, y]) < 160 for x in range(width)) < width * 0.6:
            break
        line_rows += 1
    if not line_rows:
        return None

    left, top, _, _ = component.box
    line_top = height - line_rows
    stripe_pixels = crop.crop((0, line_top, width, height)).point(
        lambda value: 255 if value < 160 else 0,
    )
    stripe_box = stripe_pixels.getbbox()
    if stripe_box is None:
        return None
    beam = Component((left + stripe_box[0], top + line_top + stripe_box[1],
                      left + stripe_box[2], top + line_top + stripe_box[3]),
                     stripe_pixels.histogram()[255])
    if line_rows > max(4, round(digit_height * 0.17)):
        return None

    head_pixels = crop.crop((0, 0, width, line_top))
    columns: list[tuple[int, int]] = []
    start: int | None = None
    for x in range(width):
        column_ink = any(
            cast(int, head_pixels.getpixel((x, y))) < 160 for y in range(line_top)
        )
        if column_ink and start is None:
            start = x
        elif not column_ink and start is not None:
            columns.append((start, x))
            start = None
    if start is not None:
        columns.append((start, width))
    columns = [column for column in columns
               if column[1] - column[0] >= max(2, round(digit_height * 0.15))]
    if not 2 <= len(columns) <= 3:
        return None

    pieces: list[tuple[Component, DigitMatch]] = []
    for x1, x2 in columns:
        piece_mask = head_pixels.crop((x1, 0, x2, line_top)).point(
            lambda value: 255 if value < 160 else 0,
        )
        box = piece_mask.getbbox()
        if box is None:
            return None
        piece = Component((left + x1 + box[0], top + box[1], left + x1 + box[2],
                           top + box[3]), piece_mask.histogram()[255])
        if (not digit_height * 0.2 <= piece.width <= digit_height
                or abs(piece.height - digit_height) > max(3, digit_height * 0.12)
                or not 0 <= beam.box[1] - piece.box[3] <= digit_height * 0.55
                or beam.width < max(10, round(piece.width * 0.65))
                or min(piece.box[2], beam.box[2]) - max(piece.box[0], beam.box[0])
                < piece.width * 0.65):
            return None
        if not templates:
            return None
        page_match = classify_digit(gray, piece, page_templates=templates)
        if page_match is None or page_match[1] < 0.9:
            return None
        pieces.append((piece, page_match))
    if (max(piece.center_y for piece, _ in pieces)
            - min(piece.center_y for piece, _ in pieces) > digit_height * 0.3):
        return None
    return pieces, beam


def _beam_supported_digit(
    gray: Image.Image, component: Component, height: int, anchors: tuple[Box, ...],
    barlines: tuple[int, ...],
) -> DigitMatch | None:
    """Check a narrow glyph against two printed duration tiers shared with a note."""
    left, _, right, _ = component.box
    if (not height * 0.8 <= component.height <= height
            or not height * 0.2 <= component.width <= height * 0.5
            or any(left < box[2] and box[0] < right for box in anchors)):
        return None
    previous = max((box for box in anchors if box[2] <= left), default=None,
                   key=lambda box: box[2])
    following = min((box for box in anchors if box[0] >= right), default=None)
    if not previous or not following or not any(
        has_shared_duration_tiers(gray, component.box, peer, barlines)
        for peer in (previous, following)
    ):
        return None
    ranked = sorted(((digit_shape_similarity(gray, component, digit), digit)
                     for digit in "01234567"), reverse=True)
    score, digit = ranked[0]
    # The two source tiers corroborate short digit shapes that ordinary row OCR rejects.
    if score < 0.55 or score - ranked[1][0] < 0.04:
        return None
    reading = image_digit(gray, component.box, tight_padding=True)
    if reading is not None and reading[0] == digit and reading[1] >= 0.99:
        return digit, reading[1], True
    return None


def _recover_fragmented_heads(
    gray: Image.Image, group: list[tuple[Component, DigitMatch]], components: list[Component],
    claimed: set[Box], barlines: tuple[int, ...], templates: tuple[tuple[str, int], ...],
) -> list[tuple[Component, DigitMatch]]:
    """Rejoin two close vertical fragments corroborated by paired duration strokes."""
    if len(group) < 5 or not barlines:
        return []
    height = median(part.height for part, _ in group)
    xs = [(part.box[0] + part.box[2]) / 2 for part, _ in group]
    if min(xs) == max(xs):
        return []
    slope, intercept = linear_regression(xs, [part.center_y for part, _ in group])
    anchors = tuple(part.box for part, _ in group)
    parts = sorted((part for part in components
                    if part.box not in claimed and height * 0.15 <= part.height <= height * 0.78
                    and part.width <= height * 0.8
                    and abs(part.center_y - slope * (part.box[0] + part.box[2]) / 2 - intercept)
                    <= height * 0.5), key=lambda part: part.box[1])
    candidates = []
    for i, top in enumerate(parts):
        for bottom in parts[i + 1:]:
            gap = bottom.box[1] - top.box[3]
            if gap > max(1, height * 0.12):
                break
            if gap < 0 or (min(top.box[2], bottom.box[2]) - max(top.box[0], bottom.box[0])
                           < min(top.width, bottom.width) * 0.5):
                continue
            left = min(top.box[0], bottom.box[0])
            right = max(top.box[2], bottom.box[2])
            box = left, top.box[1], right, bottom.box[3]
            head = Component(box, top.area + bottom.area)
            if (not height * 0.82 <= head.height <= height * 1.12
                    or not height * 0.2 <= head.width <= height * 0.85
                    or abs(head.center_y - slope * (left + right) / 2 - intercept) > height * 0.22
                    or any(left < anchor[2] and anchor[0] < right for anchor in anchors)
                    or not any(0 <= left - anchor[2] <= height * 3 for anchor in anchors)
                    or not any(0 <= anchor[0] - right <= height * 3 for anchor in anchors)
                    or not has_parallel_duration_tiers(gray, box, barlines)):
                continue
            candidates.append((head, top, bottom))
    owners = Counter(part for _, top, bottom in candidates for part in (top, bottom))
    found: list[tuple[Component, DigitMatch]] = []
    for head, top, bottom in candidates:
        if owners[top] != 1 or owners[bottom] != 1 or any(
            other != head and head.box[0] < other.box[2] and other.box[0] < head.box[2]
            for other, _, _ in candidates
        ):
            continue
        reading = image_digit(gray, head.box, tight_padding=True)
        if (reading is None or reading[1] < 0.99
                or digit_shape_similarity(gray, head, reading[0]) < MIN_DIGIT_VECTOR_SUPPORT
                or ocr_digit_has_page_conflict(gray, head, reading[0], templates)):
            continue
        components.remove(top)
        components.remove(bottom)
        components.append(head)
        claimed.update((top.box, bottom.box, head.box))
        found.append((head, (*reading, True)))
    return found


def _recover_curve_fused_heads(
    gray: Image.Image, group: list[tuple[Component, DigitMatch]], components: list[Component],
    claimed: set[Box], barlines: tuple[int, ...], templates: tuple[tuple[str, int], ...],
    *, enlarged: bool = False,
) -> list[tuple[Component, DigitMatch]]:
    """Use the established digit band to separate heads attached to curves or underlines."""
    if len(group) < 8 or not barlines:
        return []
    height = median(part.height for part, _ in group)
    anchors = [part for part, _ in group]
    found: list[tuple[Component, DigitMatch]] = []
    # Enlarging small print can bridge strokes that were distinct in the source.
    minimum_width = 0.5 if enlarged else 2.5
    minimum_height = 1.1 if enlarged else 1.25
    for parent in components:
        left, top, right, bottom = parent.box
        if (parent.box in claimed or not height * minimum_width <= parent.width <= height * 6
                or not height * minimum_height <= parent.height <= height * 2
                or any(left < x < right for x in barlines)):
            continue
        center = (left + right) / 2
        nearby = sorted(anchors, key=lambda part: abs((part.box[0] + part.box[2]) / 2 - center))[:8]
        upper = round(median(part.box[1] for part in nearby))
        lower = round(median(part.box[3] for part in nearby))
        curve = (parent.width >= height * 1.1
                 and height * 0.25 <= upper - top <= height
                 and abs(bottom - lower) <= height * 0.22)
        underline = (enlarged and abs(top - upper) <= height * 0.12
                     and height * 0.12 <= bottom - lower <= height * 0.30)
        if not (curve or underline):
            continue
        anchored = any(left <= (part.box[0] + part.box[2]) / 2 <= right
                       and top <= part.center_y <= bottom for part in anchors)
        if not enlarged and not anchored:
            continue
        pieces: list[tuple[Component, DigitMatch]] = []
        for piece in connected_components(gray.crop((left, upper, right, lower))):
            x0, y0, x1, y1 = piece.box
            box = left + x0, upper + y0, left + x1, upper + y1
            if (not height * 0.8 <= piece.height <= height
                    or not height * 0.25 <= piece.width <= height * 0.92
                    or any(box[0] < part.box[2] and part.box[0] < box[2]
                           for part in anchors)):
                continue
            head = Component(box, piece.area)
            if underline and not recover_faint_duration_tier(gray, box, barlines, 0):
                continue
            reading = image_digit(gray, box, tight_padding=True)
            if (reading is None or reading[1] < 0.995
                    or digit_shape_similarity(gray, head, reading[0]) < 0.65
                    or ocr_digit_has_page_conflict(gray, head, reading[0], templates)):
                continue
            pieces.append((head, (*reading, True)))
        if curve and not anchored and len(pieces) < 2:
            continue
        for head, match in pieces:
            claimed.add(head.box)
            anchors.append(head)
            found.append((head, match))
    return found


def _anchored_row_characters(
    readings: tuple[tuple[str, float, float], ...],
    group: list[tuple[Component, DigitMatch]], height: int,
) -> list[tuple[str, float, float]]:
    characters: list[tuple[str, float, float]] = []
    for item in sorted(readings, key=lambda item: item[2]):
        if characters and item[2] - characters[-1][2] <= height * 0.2:
            characters[-1] = max(characters[-1], item, key=lambda value: value[1])
        else:
            characters.append(item)
    if sum(any(digit == match[0] and component.box[0] <= center <= component.box[2]
               for digit, _, center in characters) for component, match in group) < 3:
        return []
    return characters


def _needs_row_retry(
    gray: Image.Image, component: Component, height: int,
    characters: list[tuple[str, float, float]],
) -> bool:
    if component.width > height:
        return True
    owned = [(digit, score) for digit, score, center in characters
             if component.box[0] <= center < component.box[2]]
    # Rests can enter the row evidence below the normal digit confidence threshold.
    if len(owned) > 1 or any(score < 0.9 for _, score in owned):
        return True
    if supported_digit_shapes(gray, component) != {digit for digit, _ in owned}:
        return True
    # Keep the second segmentation if a cut could produce two full-height digit pieces.
    min_width = ceil(height * 0.2)
    if component.width < 2 * min_width:
        return False
    ink = gray.crop(component.box).point(lambda value: 255 if value < 160 else 0)
    min_height = height - max(3, height * 0.12)
    for cut in range(min_width, component.width - min_width + 1):
        left = ink.crop((0, 0, cut, ink.height)).getbbox()
        right = ink.crop((cut, 0, ink.width, ink.height)).getbbox()
        if left and right and min(left[3] - left[1], right[3] - right[1]) >= min_height:
            return True
    return False


def _recover_row_digits(
    group: list[tuple[Component, DigitMatch]], components: list[Component],
    height: int, gray: Image.Image, claimed: set[Box],
    templates: tuple[tuple[str, int], ...] = (),
    antialiased_templates: tuple[tuple[str, int], ...] = (),
    *, barlines: tuple[int, ...] = (), shared_beams: dict[Box, Box] | None = None,
) -> list[tuple[Component, DigitMatch]]:
    """Recover unresolved row ink without changing already accepted note glyphs."""
    height = round(median(component.height for component, _ in group))
    xs = [(component.box[0] + component.box[2]) / 2 for component, _ in group]
    ys = [component.center_y for component, _ in group]
    center_y = sum(ys) / len(ys)
    slope, intercept = linear_regression(xs, ys) if len(set(xs)) > 1 else (0, ys[0])
    row_candidates = []
    for component in components:
        if component.box in claimed or not height * 0.2 <= component.width <= gray.width:
            continue
        predicted_y = slope * (component.box[0] + component.box[2]) / 2 + intercept
        if min(abs(component.center_y - center_y),
               abs(component.center_y - predicted_y)) <= height * 0.3:
            row_candidates.append(component)
    unresolved = [component for component in row_candidates
                  if abs(component.height - height) <= max(3, height * 0.12)]
    beam_candidates = (
        [component for component in row_candidates if component.width > height]
        if shared_beams is not None else []
    )
    found = []
    for component in unresolved:
        if component.width <= height and (page_match := match_page_digit(
            gray, component, templates,
        )) is not None:
            found.append((component, page_match))
            claimed.add(component.box)
    if shared_beams is not None:
        for component in beam_candidates:
            if component.box in claimed:
                continue
            beamed = _beamed_digit_group(gray, component, height, templates)
            if beamed is None:
                continue
            pieces, beam = beamed
            if any(beam.box[0] < bar < beam.box[2] for bar in barlines):
                continue
            assignments: list[tuple[tuple[Component, DigitMatch], Component, bool]] = []
            owner_boxes: set[Box] = set()
            valid = True
            for piece, page_match in pieces:
                piece_left, piece_top, piece_right, piece_bottom = piece.box
                piece_area = (piece_right - piece_left) * (piece_bottom - piece_top)
                aliases = {
                    candidate[0].box: candidate
                    for candidate in (*group, *found)
                    if (
                        max(0, min(piece_right, candidate[0].box[2])
                            - max(piece_left, candidate[0].box[0]))
                        * max(0, min(piece_bottom, candidate[0].box[3])
                              - max(piece_top, candidate[0].box[1]))
                        >= min(piece_area, (candidate[0].box[2] - candidate[0].box[0])
                                * (candidate[0].box[3] - candidate[0].box[1])) * 0.8
                    )
                }
                if len(aliases) > 1:
                    valid = False
                    break
                owner = next(iter(aliases.values()), (piece, page_match))
                is_new = not aliases
                gap = beam.box[1] - owner[0].box[3]
                owner_left, _, owner_right, _ = owner[0].box
                beam_overlap = min(owner_right, beam.box[2]) - max(owner_left, beam.box[0])
                if (not 0 <= gap <= height * 0.55
                        or beam.width < max(10, round(owner[0].width * 0.65))
                        or beam_overlap < owner[0].width * 0.65):
                    valid = False
                    break
                if owner[0].box in owner_boxes:
                    valid = False
                    break
                owner_boxes.add(owner[0].box)
                assignments.append((owner, piece, is_new))
            partitioned_area = beam.area + sum(
                piece.area for _, piece, is_new in assignments if is_new
            )
            has_alias = any(not is_new for _, _, is_new in assignments)
            if (partitioned_area > component.area
                    or not has_alias and partitioned_area != component.area):
                valid = False
            if not valid:
                continue

            components.remove(component)
            components.append(beam)
            component_boxes = {existing.box for existing in components}
            for owner, piece, is_new in assignments:
                if is_new:
                    components.append(piece)
                    component_boxes.add(piece.box)
                    found.append((piece, owner[1]))
                elif owner[0].box not in component_boxes:
                    components.append(owner[0])
                    component_boxes.add(owner[0].box)
                if owner[0].box[3] == beam.box[1]:
                    shared_beams[owner[0].box] = beam.box
                claimed.add(owner[0].box)
            claimed.add(component.box)
    if antialiased_templates and len(group) >= 3:
        # The existing sloped row band admits tilted page-font matches before
        # OCR narrows candidates to its straight band. Keep that geometry while
        # applying the same strict support and vector checks to the new bank.
        for component in unresolved:
            predicted_y = slope * (component.box[0] + component.box[2]) / 2 + intercept
            if (component.box in claimed or component.width > height
                    or abs(component.center_y - center_y) <= height * 0.3
                    or abs(component.center_y - predicted_y) > height * 0.3):
                continue
            antialias_match = match_page_digit(
                gray, component, antialiased_templates, antialias=True,
            )
            if antialias_match is not None and digit_shape_similarity(
                gray, component, antialias_match[0],
            ) >= (
                MIN_DIGIT_VECTOR_SUPPORT
            ):
                found.append((component, antialias_match))
                claimed.add(component.box)
    if shared_beams is not None and templates and barlines and len(group) >= 5:
        anchors = tuple(component.box for component, _ in (*group, *found))
        for component in row_candidates:
            if component.box in claimed:
                continue
            beam_match = _beam_supported_digit(gray, component, height, anchors, barlines)
            if beam_match is not None:
                found.append((component, beam_match))
                claimed.add(component.box)
    # Page-font matches can follow tilt; uncorroborated OCR keeps its existing row band.
    unresolved = [component for component in unresolved if component.box not in claimed
                  and abs(component.center_y - center_y) <= height * 0.3]
    if not unresolved:
        return found
    top = min(component.box[1] for component, _ in group)
    bottom = max(component.box[3] for component, _ in group)
    box = (0, top, gray.width, bottom)
    first = music_characters(gray, box, (0.2,))
    characters = _anchored_row_characters(first, group, height)
    if any(_needs_row_retry(gray, c, height, characters) for c in unresolved):
        second = music_characters(gray, box, (0.3,))
        characters = _anchored_row_characters(first + second, group, height)
    if not characters:
        return found
    for component in unresolved:
        left, upper, right, lower = component.box
        owned = [(digit, score, center) for digit, score, center in characters
                 if left <= center < right]
        if len(owned) > 1 and component.width > height * len(owned) * 1.6:
            continue
        if component.width <= height and len(owned) > 1:
            single = [item for item in owned
                      if digit_shape_similarity(
                          gray, component, item[0],
                      ) >= MIN_DIGIT_VECTOR_SUPPORT]
            if single:
                owned = [max(single, key=lambda item: item[1])]
        if (component.width <= height and len(owned) <= 1
                and (not owned or digit_shape_similarity(
                    gray, component, owned[0][0],
                ) < MIN_DIGIT_VECTOR_SUPPORT)):
            match = image_digit(gray, component.box, tight_padding=True)
            if match is not None:
                owned = [(match[0], match[1], (left + right) / 2)]
        pieces = _split_digit_cluster(gray, component, owned, height)
        if any(ocr_digit_has_page_conflict(gray, piece, match[0], templates)
               for piece, match in pieces):
            pieces = []
        if not pieces and component.width <= height:
            if (ambiguous_match := match_ambiguous_page_digit(
                gray, component, templates,
            )) is not None:
                pieces = [(component, ambiguous_match)]
        if not pieces and component.width > height:
            pieces = _split_page_digit_cluster(gray, component, height, templates)
        if not pieces and antialiased_templates and len(group) >= 3:
            if component.width <= height:
                antialias_match = match_page_digit(
                    gray, component, antialiased_templates, antialias=True,
                )
                if antialias_match is not None and digit_shape_similarity(
                    gray, component, antialias_match[0],
                ) >= (
                    MIN_DIGIT_VECTOR_SUPPORT
                ):
                    pieces = [(component, antialias_match)]
            else:
                pieces = _split_page_digit_cluster(
                    gray, component, height, antialiased_templates, antialias=True,
                )
        if pieces:
            components.remove(component)
            components.extend(piece for piece, _ in pieces)
            found.extend(pieces)
            claimed.update(piece.box for piece, _ in pieces)
    return found


def _by_local_brace(
    group: list[tuple[Component, DigitMatch]],
    components: list[Component], width: int, digit_height: int,
) -> bool:
    left = min(component.box[0] for component, _ in group)
    right = max(component.box[2] for component, _ in group)
    top = min(component.box[1] for component, _ in group)
    bottom = max(component.box[3] for component, _ in group)
    center_y = sum(component.center_y for component, _ in group) / len(group)

    def touches_branch_edge(brace: Component) -> bool:
        tolerance = digit_height * 0.5
        return (
            abs(center_y - brace.box[1]) <= digit_height * 1.25
            and top <= brace.box[1] + tolerance
            and bottom >= brace.box[1] - tolerance
            or abs(center_y - brace.box[3]) <= digit_height * 1.25
            and top <= brace.box[3] + tolerance
            and bottom >= brace.box[3] - tolerance
        )

    return any(
        width * 0.10 < component.box[0] < width * 0.85
        and (
            component.box[2] < left <= component.box[2] + digit_height * 3
            or right < component.box[0] <= right + width * 0.17
        )
        and (component.box[1] < center_y < component.box[3]
             or touches_branch_edge(component))
        and digit_height * 2.5 <= component.height <= digit_height * 6
        and component.height >= component.width * 5
        for component in components
    )


def _compact_bracketed_group(
    group: list[tuple[Component, DigitMatch]], components: list[Component], gray: Image.Image,
) -> bool:
    if len(group) < 3:
        return False
    boxes = tuple(component.box for component, _ in sorted(group, key=lambda pair: pair[0].box[0]))
    height = median(box[3] - box[1] for box in boxes)
    centers = [(box[0] + box[2]) / 2 for box in boxes]
    return (
        median(b - a for a, b in zip(centers, centers[1:], strict=False)) <= height * 1.7
        and bool(row_parentheses(boxes, height, components, gray))
    )


def _compact_accompaniment_group(
    group: list[tuple[Component, DigitMatch]], components: list[Component],
    gray: Image.Image, host: MusicRow,
) -> bool:
    """Accept a small BZ row when notation or its host gives independent support."""
    if len(group) < 3:
        return False
    boxes = tuple(component.box for component, _ in sorted(group, key=lambda pair: pair[0].box[0]))
    height = median(box[3] - box[1] for box in boxes)
    centers = [(box[0] + box[2]) / 2 for box in boxes]
    if median(b - a for a, b in zip(centers, centers[1:], strict=False)) > height * 4.5:
        return False
    if row_parentheses(boxes, height, components, gray):
        return True

    first, last = centers[0], centers[-1]
    boundaries = (host.box[0], *host.barlines, host.box[2])
    confined_to_measure = any(
        left <= first and last <= right
        for left, right in zip(boundaries, boundaries[1:], strict=False)
    )
    if not confined_to_measure:
        return False
    host_centers = [(note.box[0] + note.box[2]) / 2 for note in host.notes]
    support_x = (*host_centers, *host.barlines)
    return any(abs(center - support) <= height * 0.85
               for center in centers for support in support_x)


def _prepare_image(path: Path) -> _PreparedImage:
    """Read a page and prepare source-coordinate recognition components."""
    source_gray = _read_page(path)
    recognition_gray = normalize_recognition_contrast(source_gray)
    excluded = _qr_regions(recognition_gray)
    components = _score_components(recognition_gray, excluded)
    source_components = components
    scale = _working_scale(
        components, recognition_gray.width, recognition_gray.height, recognition_gray,
    )
    working_size = (
        max(1, round(recognition_gray.width * scale)),
        max(1, round(recognition_gray.height * scale)),
    )
    transform = _CoordinateTransform(recognition_gray.size, working_size)
    gray = recognition_gray
    if not transform.is_identity:
        gray = recognition_gray.resize(working_size, Image.Resampling.LANCZOS)
        excluded = tuple(transform.to_working_box(box) for box in excluded)
        components = _score_components(gray, excluded)
    return _PreparedImage(
        source_gray, recognition_gray, source_components, gray, components, excluded, transform,
    )


class _WorkingRowCandidates(NamedTuple):
    candidates: list[tuple[Component, DigitMatch]]
    digit_height: int
    barline_candidates: list[Component]
    possible_bars: list[Component]
    short_bars: frozenset[Component]


def _classify_working_row_candidates(
    gray: Image.Image, components: list[Component],
    *, enlarged: bool = False,
) -> _WorkingRowCandidates | None:
    trusted = [
        (component, match)
        for component in components
        if (match := classify_digit(gray, component, allow_ocr=False)) is not None
    ]
    known_boxes = {component.box for component, _ in trusted}
    trusted_heights = Counter(round(component.height / 3) * 3 for component, _ in trusted)
    trusted_height = trusted_heights.most_common(1)[0][0] if trusted_heights else 0
    trusted_main = [
        (component, match) for component, match in trusted
        if abs(component.height - trusted_height) <= max(3, trusted_height * 0.12)
    ]
    trusted_templates = page_digit_templates(gray, trusted_main)
    trusted_rows = [
        sum(component.center_y for component, _ in group) / len(group)
        for group in _groups(trusted_main, trusted_height)
        if len(group) >= 3 and (
            max(component.box[2] for component, _ in group)
            - min(component.box[0] for component, _ in group) >= gray.width * 0.12
            or _compact_bracketed_group(group, components, gray)
        )
    ] if trusted_height else []
    if trusted_height:
        trusted_rows.extend(bracketed_row_centers(components, trusted_height, gray))
    possible_bars = [
        component for component in components
        if component.width <= max(8, component.height * 0.2)
        and 25 <= component.height <= 180
    ]
    fallback_heights = Counter(
        round(component.height / 3) * 3 for component in components
        if not trusted_rows
        and MIN_NOTE_DIGIT_HEIGHT <= component.height <= MAX_DIGIT_HEIGHT
        and component.height * 0.2 <= component.width <= component.height
        and component.area >= max(18, component.height)
    )
    fallback_height, fallback_count = (
        fallback_heights.most_common(1)[0] if fallback_heights else (0, 0)
    )
    height = trusted_height if trusted_rows else fallback_height
    short_bars = (
        _short_measure_bars(possible_bars, components, height, gray) if enlarged else frozenset()
    )
    candidates = [pair for pair in trusted if pair[0] not in short_bars]
    for component in components:
        if component.box in known_boxes or component in short_bars:
            continue
        # Use the same music-height band as row grouping when no template row is available.
        anchor_height = fallback_height if fallback_count >= 12 and (
            abs(component.height - fallback_height) <= max(3, fallback_height * 0.12)
        ) else component.height
        if not (
            any(abs(component.center_y - bar.center_y) <= height * 0.4 for bar in short_bars)
            or any(
                _barline(bar, component.center_y, component.height, gray)
                or _barline(bar, component.center_y, anchor_height, gray)
                or _barline(bar, component.center_y, component.height, gray, shared=True)
                or _barline(bar, component.center_y, anchor_height, gray, shared=True)
                for bar in possible_bars
            )
            or any(abs(component.center_y - y) <= component.height * 0.4 for y in trusted_rows)
        ):
            continue
        match = classify_digit(gray, component, page_templates=trusted_templates)
        if match is not None:
            candidates.append((component, match))
    if not candidates:
        return None
    heights = Counter(round(component.height / 3) * 3 for component, _ in candidates)
    digit_height = (
        trusted_height if trusted_rows else
        fallback_height if fallback_count >= 12 else heights.most_common(1)[0][0]
    )
    barline_candidates = [
        *possible_bars, *_fragmented_vertical_barlines(components, digit_height, gray),
    ]
    return _WorkingRowCandidates(
        candidates, digit_height, barline_candidates, possible_bars, short_bars,
    )


def _row_shape_supported(
    group: list[tuple[Component, DigitMatch]],
    row: MusicRow,
    barline_candidates: list[Component],
    page_width: int,
    digit_height: int,
    *,
    local_branch: bool,
) -> bool:
    if local_branch:
        return True
    if len(group) < 3 and not (
        len(row.barlines) >= 2
        and len(row_sustains(tuple(note.box for note in row.notes), row.unresolved_marks)) >= 3
    ):
        return False
    left = group[0][0].box[0]
    if group[-1][0].box[0] - left >= page_width * 0.12:
        return True
    if not row.barlines:
        return False
    barline_gap: float = digit_height
    if len(group) >= 3:
        # A short measure can place its closing bar about one local note spacing away.
        starts = [component.box[0] for component, _ in group]
        spacing = median(b - a for a, b in zip(starts, starts[1:], strict=False))
        barline_gap = max(digit_height, min(spacing, 2 * digit_height))
    right = group[-1][0].box[2] + barline_gap
    row_y = sum(component.center_y for component, _ in group) / len(group)
    return any(
        left <= bar.box[0] <= right
        and bar.box[1] < row_y < bar.box[3]
        and bar.box[0] in row.barlines
        for bar in barline_candidates
    )


def _short_row_below_printed_key(
    group: list[tuple[Component, DigitMatch]], row: MusicRow, gray: Image.Image,
    components: list[Component], digit_height: int,
) -> bool:
    if len(group) < 3 or row.barlines or any(
        from_ocr or confidence < MIN_PAGE_DIGIT_SUPPORT for _, (_, confidence, from_ocr) in group
    ):
        return False
    if any(
        not digit_height <= right.box[0] - left.box[0] <= 4 * digit_height
        for (left, _), (right, _) in zip(group, group[1:], strict=False)
    ):
        return False
    left, top, _, _ = row.box
    header = [
        component for component in components
        if left - 2 * digit_height <= component.box[0] <= left + 5 * digit_height
        and top - 6 * digit_height <= component.box[1]
        and component.box[3] < top - 8
    ]
    return printed_key_component_span(gray, header) is not None


def _recognize_working_rows(
    prepared: _PreparedImage,
) -> tuple[PageObservation, int] | None:
    """Keep digit recovery and row/overlay ownership together in working coordinates."""
    gray, components, excluded, transform = (
        prepared.working_gray, prepared.working_components,
        prepared.working_excluded, prepared.transform,
    )
    resized = not transform.is_identity
    classification = _classify_working_row_candidates(
        gray, components, enlarged=transform.scale_y > 1,
    )
    if classification is None:
        return None
    candidates = classification.candidates
    digit_height = classification.digit_height
    barline_candidates = classification.barline_candidates
    possible_bars = classification.possible_bars
    main = [
        (component, match)
        for component, match in candidates
        if abs(component.height - digit_height) <= max(3, digit_height * 0.12)
    ]
    alternate = [
        (component, match) for component, match in candidates
        if digit_height * 0.75 <= component.height < digit_height
        and abs(component.height - digit_height) > max(3, digit_height * 0.12)
    ]
    for group in _groups(alternate, digit_height):
        first_main = min((
            base.box[0] for base, _ in main
            if abs(base.center_y - group[0][0].center_y) <= digit_height * 0.3
        ), default=None)
        prefix = [pair for pair in group if first_main is None or pair[0].box[0] < first_main]
        admitted = group if len(prefix) >= 3 else [
            pair for pair in group if first_main is not None and pair[0].box[0] > first_main
        ]
        if admitted and sum(
            _barline(bar, group[0][0].center_y, digit_height, gray)
            and bar.height >= digit_height * 1.5 for bar in possible_bars
        ) >= 2:
            main.extend(admitted)
    known_boxes = {component.box for component, _ in main} | {
        bar.box for bar in classification.short_bars
    }
    shared_beams: dict[Box, Box] = {}

    def known_barlines(group: list[tuple[Component, DigitMatch]]) -> tuple[int, ...]:
        row_y = sum(component.center_y for component, _ in group) / len(group)
        return tuple(sorted({
            bar.box[0] for bar in possible_bars
            if _barline(bar, row_y, digit_height, gray,
                        short_bars=classification.short_bars)
        }))

    templates = page_digit_templates(gray, main)
    antialiased_templates = page_digit_templates(gray, main, antialias=True)
    for group in _groups(main, digit_height):
        # Glyph recovery fills an established staff; it must not create a fragmentary row.
        established = (max(component.box[2] for component, _ in group)
                       - min(component.box[0] for component, _ in group) >= gray.width * 0.12
                       or _by_local_brace(group, components, gray.width, digit_height))
        if established and len(group) >= 3 and any(
            _barline(bar, group[0][0].center_y, digit_height, gray,
                     short_bars=classification.short_bars) for bar in possible_bars
        ):
            row_bars = known_barlines(group)
            recovered = _recover_row_digits(
                group, components, digit_height, gray, known_boxes, templates,
                antialiased_templates, barlines=row_bars,
                shared_beams=shared_beams,
            )
            recovered.extend(_recover_fragmented_heads(
                gray, [*group, *recovered], components, known_boxes, row_bars, templates,
            ))
            recovered.extend(_recover_curve_fused_heads(
                gray, [*group, *recovered], components, known_boxes, row_bars, templates,
                enlarged=transform.scale_y > 1,
            ))
            main.extend(recovered)
            candidates.extend(recovered)
    main_groups = _groups(main, digit_height)
    row_records: list[tuple[list[tuple[Component, DigitMatch]], MusicRow, bool]] = []
    for group in main_groups:
        group.sort(key=lambda pair: pair[0].box[0])
        local_branch = _by_local_brace(group, components, gray.width, digit_height)
        row = _music_row(
            group, components, digit_height, gray, joined_underlines=resized,
            barline_candidates=barline_candidates,
            short_bars=classification.short_bars,
            shared_beams=shared_beams,
        )
        shape_supported = _row_shape_supported(
            group, row, barline_candidates, gray.width, digit_height, local_branch=local_branch,
        )
        row_records.append((group, row, shape_supported))

    accepted: dict[int, MusicRow] = {
        index: row
        for index, (group, row, shape_supported) in enumerate(row_records)
        if shape_supported and (not all(match[2] for _, match in group) or row.barlines)
    }
    if not accepted:
        # A nearby Jianpu key can establish a compact first row with no closing bar.
        for index, (group, row, shape_supported) in enumerate(row_records):
            if not shape_supported and _short_row_below_printed_key(
                group, row, gray, components, digit_height,
            ):
                accepted[index] = row
                break
    ordinary_rows = list(accepted.values())
    tolerance = max(2, round(digit_height * 0.25))
    for index, (group, row, shape_supported) in enumerate(row_records):
        if not shape_supported or index in accepted or not all(
            match[2] for _, match in group
        ):
            continue
        shared_positions = _shared_barline_support(
            row, ordinary_rows, possible_bars, digit_height, gray,
        )
        if not shared_positions:
            continue
        shared_row = _music_row(
            group, components, digit_height, gray, joined_underlines=resized,
            barline_candidates=barline_candidates,
            shared_barline_positions=shared_positions,
            shared_beams=shared_beams,
        )
        shared_barlines = _matched_barline_positions(
            shared_row.barlines, shared_positions, tolerance,
        )
        required = max(3, ceil(min(len(shared_positions), len(shared_row.barlines)) * 0.6))
        if len(shared_barlines) >= required:
            accepted[index] = replace(shared_row, barlines=shared_barlines)

    for index, (group, _row, shape_supported) in enumerate(row_records):
        if index in accepted or not shape_supported:
            continue
        faint_bars = _faint_supported_barlines(
            gray, components, group, digit_height, barline_candidates,
        )
        if not faint_bars:
            continue
        recovered = _recover_row_digits(
            group, components, digit_height, gray, known_boxes, templates,
            antialiased_templates,
            barlines=tuple(sorted(set(_row.barlines) | {bar.box[0] for bar in faint_bars})),
            shared_beams=shared_beams,
        )
        group.extend(recovered)
        candidates.extend(recovered)
        row = _music_row(
            group, components, digit_height, gray, joined_underlines=resized,
            barline_candidates=[*barline_candidates, *faint_bars],
            short_bars=classification.short_bars | faint_bars,
            recover_short_joined=True,
            shared_beams=shared_beams,
        )
        accepted[index] = row

    rows = [accepted[index] for index in sorted(accepted)]
    row_boxes = tuple(row.box for row in rows)
    initial_groups = recognize_voice_groups(
        voice_components(components, row_boxes, digit_height, gray),
        row_boxes, gray.width, digit_height, set(),
    )
    compact_overlays = []
    converted_rows: set[int] = set()
    for index, (group, original_row, _) in enumerate(row_records):
        candidate = accepted.get(index, original_row)
        if sum(note.duration_slashes > 0 for note in candidate.notes) < len(candidate.notes) * 0.6:
            continue
        owner = compact_accompaniment_owner(
            tuple(note.box for note in candidate.notes),
            tuple(tuple(note.box for note in row.notes) for row in rows),
            initial_groups, components, gray,
        )
        if owner is not None:
            converted_rows.add(id(candidate))
            recovered = _recover_row_digits(
                group, components, digit_height, gray, known_boxes, templates,
                antialiased_templates, barlines=candidate.barlines,
                shared_beams=shared_beams,
            )
            if recovered:
                group.extend(recovered)
                candidates.extend(recovered)
            candidate = _music_row(
                group, components, digit_height, gray, joined_underlines=resized,
                accompaniment=True, barline_candidates=barline_candidates,
                shared_beams=shared_beams,
            )
            compact_overlays.append((rows[owner], candidate))
    rows = [row for row in rows if id(row) not in converted_rows]
    bz_rows = [BzOverlay(rows.index(host), accompaniment)
               for host, accompaniment in compact_overlays]
    rows = _recover_shared_barlines(rows, gray, digit_height)
    row_boxes = tuple(row.box for row in rows)
    overlays = recognize_dsb_overlays(components, row_boxes, gray.width, digit_height)
    bracketed_groups = recognize_voice_groups(
        voice_components(components, row_boxes, digit_height, gray),
        row_boxes, gray.width, digit_height,
        {index for overlay in overlays
         for index in ((overlay.lower,) if overlay.standalone
                       else (overlay.upper, overlay.lower))},
    )
    voice_groups = bracketed_groups or _repeated_aligned_voice_groups(
        tuple(rows), digit_height,
    )
    rows = _exclude_voice_label_notes(rows, bracketed_groups)
    # Broken pieces of a system brace can pass the local barline shape test.
    # Once the complete brace is known, its ink cannot also be a measure bar.
    rows = [replace(row, barlines=tuple(x for x in row.barlines if not any(
        group.box[0] <= x <= group.box[2]
        and group.box[1] <= (row.box[1] + row.box[3]) / 2 <= group.box[3]
        for group in bracketed_groups
    ))) for row in rows]
    used_braces = {overlay.box for overlay in overlays} | {
        group.box for group in bracketed_groups
    }
    closing_braces = {overlay.closing_x for overlay in overlays}
    unresolved_braces = tuple(
        component.box for component in components
        if dsb_brace_candidate(component, gray.width, digit_height)
        and component.box not in used_braces
        and component.box[0] not in closing_braces
        and any(component.box[1] < (box[1] + box[3]) / 2 < component.box[3]
                for box in row_boxes)
    )
    main_boxes = {note.box for row in rows for note in row.notes}
    main_boxes.update(note.box for overlay in bz_rows for note in overlay.row.notes)
    smaller = [
        (component, match)
        for component in components
        if component.box not in main_boxes
        and digit_height * 0.65 <= component.height <= digit_height * 0.87
        and any(
            digit_height * 1.3
            < (row.box[1] + row.box[3]) / 2 - component.center_y
            < digit_height * 3.5
            and row.box[0] < component.box[0] < row.box[2]
            for row in rows
        )
        and (match := classify_digit(
            gray, component, min_score=0.78, page_templates=templates,
        )) is not None
    ]
    known_boxes.update(component.box for component, _ in smaller)
    for group in _groups(smaller, round(digit_height * 0.78)):
        if len(group) < 3:
            continue
        group.sort(key=lambda pair: pair[0].box[0])
        group_y = sum(component.center_y for component, _ in group) / len(group)
        group_x = (group[0][0].box[0] + group[-1][0].box[2]) / 2
        host_candidates = [
            (index, (row.box[1] + row.box[3]) / 2 - group_y)
            for index, row in enumerate(rows)
            if digit_height * 1.3 < (row.box[1] + row.box[3]) / 2 - group_y
            < digit_height * 3.5
            and row.box[0] < group_x < row.box[2]
        ]
        if not host_candidates:
            continue
        host_index = min(host_candidates, key=lambda pair: pair[1])[0]
        # OCR fallback can mistake sparse lyric glyphs for note digits. A compact run
        # needs either visible parentheses or a nearby onset/barline on a single host bar.
        if not _compact_accompaniment_group(group, components, gray, rows[host_index]):
            continue
        recovered = _recover_row_digits(
            group, components, round(digit_height * 0.78), gray, known_boxes,
            barlines=rows[host_index].barlines, shared_beams=shared_beams,
        )
        group.extend(recovered)
        candidates.extend(recovered)
        group.sort(key=lambda pair: pair[0].box[0])
        if group[-1][0].box[0] - group[0][0].box[0] < digit_height * 3:
            continue
        small = _music_row(
            group, components, round(digit_height * 0.78), gray,
            joined_underlines=resized, barline_candidates=barline_candidates,
            shared_beams=shared_beams,
        )
        y = (small.box[1] + small.box[3]) / 2
        anchors = [
            (index, (row.box[1] + row.box[3]) / 2 - y)
            for index, row in enumerate(rows)
            if digit_height * 1.3 < (row.box[1] + row.box[3]) / 2 - y < digit_height * 3.5
            and row.box[0] < small.box[0] < row.box[2]
        ]
        if anchors:
            bz_rows.append(BzOverlay(min(anchors, key=lambda pair: pair[1])[0], small))
    page = PageObservation(
        *gray.size, tuple(rows), len(candidates),
        voice_groups=voice_groups, dsb_overlays=overlays, bz_overlays=tuple(bz_rows),
        unresolved_braces=unresolved_braces,
        excluded_regions=excluded,
    )
    return page, digit_height


def _row_with_working_ornaments(
    row: MusicRow, height: int, prepared: _PreparedImage, *, allow_unhooked: bool = False,
) -> MusicRow:
    gray, components, transform = (
        prepared.working_gray, prepared.working_components, prepared.transform,
    )
    boxes = tuple(note.box for note in row.notes)
    graces = row_graces(boxes, components, gray)
    notes = row.notes
    unresolved_marks = row.unresolved_marks
    if graces:
        grace_sources = {box for grace in graces for box in grace.source_boxes}
        removed = {index for index, note in enumerate(notes) if note.box in grace_sources}
        if removed and len(removed) < len(notes):
            notes = tuple(note for index, note in enumerate(notes) if index not in removed)
            graces = tuple(replace(
                grace,
                host=grace.host - sum(index < grace.host for index in removed),
            ) for grace in graces)
            boxes = tuple(note.box for note in notes)
            if notes:
                row = replace(row, box=(
                    min(note.box[0] for note in notes), min(note.box[1] for note in notes),
                    max(note.box[2] for note in notes), max(note.box[3] for note in notes),
                ))
        graces = tuple(replace(grace, source_boxes=()) for grace in graces)
        # Keep the scale and baseline used when the row's main modifiers were read.
        row_y = sum((note.box[1] + note.box[3]) / 2 for note in notes) / len(notes)
        grace_marks = {
            component.box for component in components
            if component.box in grace_sources or any(
                left <= (component.box[0] + component.box[2]) / 2 <= right
                and top <= component.center_y <= bottom
                for left, top, right, bottom in (grace.box for grace in graces)
            )
        }
        score_marks = [
            component for component in components
            if abs(component.center_y - row_y) <= height * 1.6
            and component.box not in grace_marks
        ]
        notes = tuple(replace(note, duration_dots=note_modifiers(
            note.box, score_marks, height, gray if not transform.is_identity else None,
            min(([notes[index + 1].box[0]] if index + 1 < len(notes) else [])
                + [x for x in row.barlines if x > note.box[2]], default=None),
            duration_gray=gray,
        )[2]) for index, note in enumerate(notes))
        unresolved_marks = tuple(mark for mark in unresolved_marks if mark not in grace_marks)
    return replace(
        row,
        notes=notes,
        unresolved_marks=unresolved_marks,
        graces=graces,
        endings=row_endings(
            boxes, row.barlines, components, gray, graces, allow_unhooked=allow_unhooked,
        ),
    )


def _row_top_and_height(row: MusicRow) -> tuple[float, float]:
    return (
        median(note.box[1] for note in row.notes),
        median(note.box[3] - note.box[1] for note in row.notes),
    )


def _owns_hookless_continuation(
    rows: tuple[MusicRow, ...], index: int, segment: EndingSegment,
    voice_rows: tuple[int, ...],
) -> bool:
    if index not in voice_rows:
        return False
    position = voice_rows.index(index)
    if not 0 < position < len(voice_rows) - 1:
        return False
    previous_top, _ = _row_top_and_height(rows[voice_rows[position - 1]])
    current_top, current_height = _row_top_and_height(rows[index])
    if not previous_top < current_top:
        return False
    if not previous_top <= segment.box[1] < current_top:
        return False
    offset = (current_top - segment.box[1]) / current_height
    tolerance = 0.25
    opening = None
    opening_position = -1
    for prior_position, row_index in enumerate(voice_rows[:position]):
        for frame in rows[row_index].endings:
            if frame.opens:
                opening = frame if not frame.closed else None
                opening_position = prior_position if opening is not None else -1
            elif frame.closed:
                opening = None
                opening_position = -1
    if opening is None:
        return False

    opening_row = rows[voice_rows[opening_position]]
    opening_top, opening_height = _row_top_and_height(opening_row)
    if (
        abs(segment.box[2] - opening.box[2]) > max(2, current_height * 0.25)
        or abs(offset - (opening_top - opening.box[1]) / opening_height) > tolerance
    ):
        return False

    for closing_position in range(position + 1, len(voice_rows)):
        closing_row = rows[voice_rows[closing_position]]
        closing_top, closing_height = _row_top_and_height(closing_row)
        for closing in closing_row.endings:
            if closing.opens or closing.closed:
                return (
                    not closing.opens
                    and closing.closed
                    and opening_top < current_top < closing_top
                    and abs(segment.box[0] - closing.box[0])
                    <= max(2, current_height * 0.25)
                    and abs(offset - (closing_top - closing.box[1]) / closing_height)
                    <= tolerance
                )
    return False


def _owned_ending_rows(
    rows: tuple[MusicRow, ...], voice_groups: tuple[tuple[int, ...], ...],
) -> tuple[MusicRow, ...]:
    owners: dict[tuple[int, int, int], tuple[float, int]] = {}
    for index, row in enumerate(rows):
        top, height = _row_top_and_height(row)
        for ending in row.endings:
            key = ending.box[:3]
            distance = (top - ending.box[1]) / height
            current = owners.get(key)
            if current is None or distance < current[0]:
                owners[key] = (distance, index)

    tracks: dict[int, list[int]] = {}
    grouped_rows: set[int] = set()
    for group in voice_groups:
        for voice_number, row_index in enumerate(group, start=1):
            tracks.setdefault(voice_number, []).append(row_index)
            grouped_rows.add(row_index)
    monophonic_rows = [index for index in range(len(rows)) if index not in grouped_rows]
    if monophonic_rows:
        tracks[0] = monophonic_rows
    elif not voice_groups:
        tracks[0] = list(range(len(rows)))
    voice_rows_by_index = {
        row_index: tuple(voice_rows)
        for voice_rows in tracks.values() for row_index in voice_rows
    }

    owned_rows = tuple(
        replace(row, endings=tuple(
            ending for ending in row.endings if owners[ending.box[:3]][1] == index
        ))
        for index, row in enumerate(rows)
    )
    result = []
    for index, row in enumerate(owned_rows):
        endings = tuple(
            ending for ending in row.endings
            if ending.opens or ending.closed
            or _owns_hookless_continuation(
                owned_rows, index, ending, voice_rows_by_index[index],
            )
        )
        result.append(replace(row, endings=endings))
    return tuple(result)


def _add_working_ornaments(
    page: PageObservation, digit_height: int, prepared: _PreparedImage,
) -> PageObservation:
    """Attach grace and ending marks before converting working coordinates."""
    rows = _owned_ending_rows(
        tuple(
            _row_with_working_ornaments(row, digit_height, prepared, allow_unhooked=True)
            for row in page.rows
        ),
        tuple(group.rows for group in page.voice_groups),
    )
    return replace(
        page,
        rows=rows,
        bz_overlays=tuple(
            replace(overlay, row=_row_with_working_ornaments(overlay.row, round(median(
                note.box[3] - note.box[1] for note in overlay.row.notes
            )), prepared))
            for overlay in page.bz_overlays
        ),
    )


def _faint_barlines(row: MusicRow, gray: Image.Image, *, final: bool = False) -> tuple[int, ...]:
    """Recover pale, straight measure strokes between independently read notes."""
    if not row.barlines or len(row.notes) < 2:
        return ()
    height = median(note.box[3] - note.box[1] for note in row.notes)
    pixels = gray.load()
    assert pixels is not None
    def pale(values: list[int]) -> bool:
        return (sum(value < 220 for value in values) >= len(values) * 0.9
                and sum(value < 160 for value in values) <= len(values) * 0.25)

    recovered = []
    for left_note, right_note in zip(row.notes, row.notes[1:], strict=False):
        left, right = left_note.box[2], right_note.box[0]
        if any(left <= x <= right for x in row.barlines):
            continue
        center = (left_note.box[1] + left_note.box[3]
                  + right_note.box[1] + right_note.box[3]) / 4
        top = max(0, round(center - height * 0.7))
        bottom = min(gray.height, round(center + height * 0.7))
        columns: list[list[int]] = []
        for x in range(left + 1, right - 1):
            values = [cast(int, pixels[x, y]) for y in range(top, bottom)]
            if not values or not pale(values):
                continue
            if not columns or columns[-1][-1] != x - 1:
                columns.append([])
            columns[-1].append(x)
        if len(columns) == 1 and len(columns[0]) <= max(2, round(height * 0.22)):
            recovered.append(columns[0][0])

    # A pale first stroke can disappear beside a strong terminal bar. Require a
    # separate intensity minimum and a brighter valley, so a dark bar's halo is ignored.
    if final:
        terminal = max(row.barlines)
        note = row.notes[-1].box
        known_group = any(0 < terminal - x <= height * 0.65 for x in row.barlines)
        if terminal - note[2] >= height * 1.5 and not known_group:
            center = (note[1] + note[3]) / 2
            top = max(0, round(center - height * 0.7))
            bottom = min(gray.height, round(center + height * 0.7))
            start = max(0, terminal - round(height * 0.55))
            samples = {x: [cast(int, pixels[x, y]) for y in range(top, bottom)]
                       for x in range(start, min(gray.width, terminal + 1))}
            if bottom > top and terminal in samples and median(samples[terminal]) < 130:
                profile = {x: median(values) for x, values in samples.items()}
                candidates = [
                    x for x in range(start + 1, terminal - 1)
                    if pale(samples[x]) and profile[x] <= 185
                    and profile[x - 1] >= profile[x] + 18
                    and max(profile[y] for y in range(x + 1, terminal)) >= profile[x] + 18
                ]
                if len(candidates) == 1:
                    recovered.append(candidates[0])
    return tuple(recovered)


def _row_with_source_marks(
    row: MusicRow, page: PageObservation, prepared: _PreparedImage,
) -> MusicRow:
    source_gray, source_components = prepared.recognition_gray, prepared.source_components
    components, transform = prepared.working_components, prepared.transform
    notes = tuple(note.box for note in row.notes)
    height = median(box[3] - box[1] for box in notes)
    others = tuple(other.box for other in (*page.rows, *(bz.row for bz in page.bz_overlays))
                   if other is not row)
    symbols = symbol_decorations(source_gray, notes, source_components, other_rows=others)
    symbol_regions = tuple(symbol.box for symbol in symbols)
    marks = [component for component in source_components if not any(
        left <= (component.box[0] + component.box[2]) / 2 <= right
        and top <= component.center_y <= bottom
        for left, top, right, bottom in symbol_regions
    )]
    parts, core = curve_core_parts(marks, source_gray, row.box[1], height)
    working_marks = [component for component in components if not any(
        left <= transform.to_source_float_x((component.box[0] + component.box[2]) / 2) <= right
        and top <= transform.to_source_float_y(component.center_y) <= bottom
        for left, top, right, bottom in symbol_regions
    )] if symbols else []
    recovered_notes = []
    for index, note in enumerate(row.notes):
        owned = tuple(symbol.token for symbol in symbols if symbol.note_index == index)
        # Tiny dots were read in the working image. Keep that scale when
        # excluding a fermata's dot, or a genuine two-pixel octave disappears.
        working_box = transform.to_working_box(note.box)
        octave = (note_modifiers(
            working_box, working_marks, transform.to_working_height(height),
        )[0]
                  if "yc" in owned
                  else note.octave or note_modifiers(
                      note.box, parts, round(height), duration_gray=core,
                  )[0])
        slashes = note.duration_slashes
        if slashes == 1 and has_parallel_duration_tiers(source_gray, note.box, row.barlines):
            slashes = 2
        elif slashes < 2:
            slashes = recover_faint_duration_tier(source_gray, note.box, row.barlines, slashes)
        recovered_notes.append(replace(
            note, octave=octave, duration_slashes=slashes,
            decorations=tuple(dict.fromkeys((*note.decorations, *owned))),
        ))
    # Freeze the independently read tiers so one recovery cannot seed the next.
    anchors = tuple(recovered_notes)
    for index, note in enumerate(anchors):
        if note.duration_slashes == 1 and any(
            peer.duration_slashes >= 2
            and (has_shared_duration_tiers(source_gray, note.box, peer.box, row.barlines)
                 or has_shared_duration_tiers(
                     source_gray, note.box, peer.box, row.barlines, interrupted=True,
                 ))
            for peer in anchors[max(0, index - 1):index + 2]
        ):
            recovered_notes[index] = replace(note, duration_slashes=2)
    recovered_dots: set[Box] = set()
    for index, note in enumerate(recovered_notes):
        if note.duration_slashes != 2 or note.octave or note.digit == "0":
            continue
        dot = lower_dot_below_double_beam(source_gray, note.box, marks, row.barlines)
        if dot is not None and not any(
            other != note.box and other[0] <= (dot[0] + dot[2]) / 2 < other[2]
            for other in notes
        ):
            recovered_notes[index] = replace(note, octave=-1)
            recovered_dots.add(dot)
    # Working-scale boxes can round outward when projected back onto the source.
    def claimed(box: Box) -> bool:
        return any(left <= (box[0] + box[2]) / 2 < right and top <= (box[1] + box[3]) / 2 < bottom
                   for left, top, right, bottom in recovered_dots)

    unresolved = tuple(box for box in row.unresolved_marks if not claimed(box) and not any(
        left <= (box[0] + box[2]) / 2 <= right
        and top <= (box[1] + box[3]) / 2 <= bottom
        for left, top, right, bottom in symbol_regions
    ))
    music = tuple(sorted((*notes, *row_sustains(notes, unresolved))))
    ending_boxes = tuple(segment.box for segment in row.endings)
    hairpins = row_hairpins(source_gray, notes, marks, other_rows=others, music_boxes=music)
    slur_marks = [component for component in marks if not any(
        component.box[2] > left and component.box[0] < right
        and top - height * 0.2 <= component.center_y <= bottom + height * 0.35
        for left, top, right, bottom in others
    ) and not any(
        component.box[0] < right and component.box[2] > left
        and component.box[1] < bottom and component.box[3] > top
        and not (
            component.box[0] < left and component.box[3] > bottom
            and component.box[2] <= notes[0][2] + height * 0.5
        )
        and not ending_box_curve(
            component, (left, top, right, bottom), notes, row.box[1],
            height, source_gray, row.barlines,
        )
        for left, top, right, bottom in ending_boxes
    ) and not any(
        left <= component.box[0] and component.box[2] <= right
        and top <= component.center_y <= bottom
        for left, top, right, bottom in (pin.box for pin in hairpins)
    )]
    origins: list[tuple[tuple[int | None, int | None], Box, int]] = []
    slurs = row_slurs(
        notes, row.box[1], height, slur_marks, source_gray, row.barlines, origins_out=origins,
    )
    mordents = attached_mordents(source_gray, notes, slurs, slur_marks)
    recovered_notes = [replace(note, decorations=tuple(dict.fromkeys((*note.decorations, "sby"))))
                       if index in mordents else note for index, note in enumerate(recovered_notes)]
    faint_bars = _faint_barlines(row, source_gray, final=bool(page.rows and row is page.rows[-1]))
    barlines = tuple(sorted((*row.barlines, *faint_bars)))
    # The slur pass excludes ink overlapping ending brackets. A numbered arc
    # has its own local shape checks and can be printed under such a bracket.
    tuplets = row_tuplets(source_gray, tuple(recovered_notes), marks, barlines)
    # Each flank can look like a short slur in isolation. The complete numbered
    # arc owns those fragments, while longer surrounding spans retain their ends.
    slurs = tuple(
        (start, end) for start, end in slurs
        if start is None or end is None
        or not any(left <= start <= end <= right for left, right in tuplets)
    )
    return replace(
        row, barlines=barlines, tuplets=tuplets,
        notes=tuple(recovered_notes), unresolved_marks=unresolved,
        pitch_mark_regions=tuple(box for box in row.pitch_mark_regions if not claimed(box)),
        slurs=slurs, slur_origins=tuple(origin for origin in origins if origin[0] in slurs),
        parentheses=row_parentheses(music, height, marks, source_gray),
        hairpins=hairpins, decoration_regions=(*symbol_regions, *(pin.box for pin in hairpins)),
    )


def _add_source_marks(page: PageObservation, prepared: _PreparedImage) -> PageObservation:
    """Use source geometry and preserve working ink for symbol-owned octave dots."""
    return replace(
        page, rows=tuple(_row_with_source_marks(row, page, prepared) for row in page.rows),
        bz_overlays=tuple(
            replace(overlay, row=_row_with_source_marks(overlay.row, page, prepared))
            for overlay in page.bz_overlays
        ),
    )


@page_digit_ocr_cache()
def recognize_image(path: Path) -> PageObservation:
    """Recognize rows and marks in stages, returning original-image coordinates."""
    prepared = _prepare_image(path)
    recognized = _recognize_working_rows(prepared)
    if recognized is None:
        return PageObservation(*prepared.source_gray.size, (), 0, excluded_regions=tuple(
            prepared.transform.to_source_box(box) for box in prepared.working_excluded
        ))
    page, digit_height = recognized
    page = _add_working_ornaments(page, digit_height, prepared)
    page = _source_coordinates(page, prepared.transform)
    return _add_source_marks(page, prepared)

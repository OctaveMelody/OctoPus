"""Printed text evidence from local raster OCR or a PDF's own text layer."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from threading import RLock
from typing import Any, cast
from unicodedata import normalize
from xml.etree import ElementTree

from PIL import Image, ImageFilter, ImageOps

from .components import (
    Box,
    BoxGeometry,
    Component,
    connected_components,
    normalize_recognition_contrast,
)
from .ocr_profiles import rapidocr_params
from .raster import page_rgb, vertical_bend

_XHTML = "{http://www.w3.org/1999/xhtml}"
MIN_TEXT_SPAN_CONFIDENCE = 0.72


@dataclass(frozen=True, slots=True)
class TextSpan(BoxGeometry):
    text: str
    box: Box
    confidence: float
    character_centers: tuple[float, ...] = ()
    lyric_baselines: tuple[float, ...] = ()
    character_boxes: tuple[Box, ...] = ()

    @property
    def center_x(self) -> float:
        return (self.box[0] + self.box[2]) / 2


@dataclass(frozen=True, slots=True)
class TextMergeConflict:
    """Conflicting PDF text readings retained for page-level review."""

    native_spans: tuple[TextSpan, ...]
    ocr_span: TextSpan

    @property
    def box(self) -> Box:
        spans = (*self.native_spans, self.ocr_span)
        return (
            min(span.box[0] for span in spans),
            min(span.box[1] for span in spans),
            max(span.box[2] for span in spans),
            max(span.box[3] for span in spans),
        )


@dataclass(frozen=True, slots=True)
class TextMergeResult:
    """Resolved page text plus the source spans used to make that decision."""

    spans: tuple[TextSpan, ...]
    conflicts: tuple[TextMergeConflict, ...]
    native_spans: tuple[TextSpan, ...]
    ocr_spans: tuple[TextSpan, ...]


_OCR_ENGINE_LOCK = RLock()
_ACTIVE_OCR_ENGINE: object | None = None


def _cached_ocr_engine() -> object | None:
    """Lazily keep one Default RapidOCR engine for the process lifetime."""
    global _ACTIVE_OCR_ENGINE
    with _OCR_ENGINE_LOCK:
        if _ACTIVE_OCR_ENGINE is not None:
            return _ACTIVE_OCR_ENGINE

        os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
        try:
            from rapidocr import RapidOCR
        except ImportError:
            return None
        engine = RapidOCR(params=rapidocr_params())
        _ACTIVE_OCR_ENGINE = cast(object, engine)
        return _ACTIVE_OCR_ENGINE


def _clear_cached_ocr_engine() -> None:
    global _ACTIVE_OCR_ENGINE
    with _OCR_ENGINE_LOCK:
        previous = _ACTIVE_OCR_ENGINE
        _ACTIVE_OCR_ENGINE = None
        del previous


setattr(_cached_ocr_engine, "cache_clear", _clear_cached_ocr_engine)  # noqa: B010


def _ocr_engine() -> object | None:
    return _cached_ocr_engine()


def _ocr_call(engine: object, image: Any, **options: Any) -> tuple[list[Any], Any]:
    """Normalize RapidOCR's structured result to the pipeline's row tuples."""
    options.setdefault("use_det", bool(options.get("return_word_box")))
    options.setdefault("use_cls", True)
    options.setdefault("use_rec", True)
    options.setdefault("return_word_box", False)
    options.setdefault("return_single_char_box", False)
    with _OCR_ENGINE_LOCK:
        try:
            result = engine(image, **options)  # type: ignore[operator]
        except Exception:
            if _ACTIVE_OCR_ENGINE is engine:
                _clear_cached_ocr_engine()
            raise
    texts = getattr(result, "txts", None)
    scores = getattr(result, "scores", None)
    if texts is None or scores is None:
        return [], getattr(result, "elapse", None)
    if len(texts) != len(scores):
        raise ValueError("RapidOCR returned mismatched text and confidence counts")
    boxes = getattr(result, "boxes", None)
    word_results = getattr(result, "word_results", ())
    if boxes is None and options.get("return_word_box"):
        # Recognition without detector geometry cannot be anchored safely to a page row.
        return [], getattr(result, "elapse", None)
    if boxes is not None and len(boxes) != len(texts):
        raise ValueError("RapidOCR returned mismatched text and box counts")
    if word_results is None:
        word_results = ()
    rows: list[Any] = []
    for index, (value, confidence) in enumerate(zip(texts, scores, strict=True)):
        text_value, score = str(value), float(confidence)
        if boxes is None:
            rows.append((text_value, score))
            continue
        polygon = boxes[index]
        if hasattr(polygon, "tolist"):
            polygon = polygon.tolist()
        row: tuple[Any, ...] = (polygon, text_value, score)
        char_line = word_results[index] if index < len(word_results) else ()
        char_items = [item for item in char_line if isinstance(item, (tuple, list))
                      and len(item) == 3 and item[2] is not None]
        if char_items:
            char_boxes = [item[2].tolist() if hasattr(item[2], "tolist") else item[2]
                          for item in char_items]
            row += (char_boxes, [str(item[0]) for item in char_items],
                    [float(item[1]) for item in char_items])
        rows.append(row)
    return rows, getattr(result, "elapse", None)


def _character_centers(
    text: str, details: list[object], scale: float = 1.0, offset: float = 0.0,
) -> tuple[float, ...]:
    """Use the recognizer's character positions rather than evenly splitting a text line."""
    geometry = _aligned_character_geometry(text, details)
    if geometry is None:
        return ()
    centers, _ = geometry
    return tuple(center * scale + offset for center in centers)


def _character_boxes(
    text: str, details: list[object], scale: float = 1.0,
    offset_x: float = 0.0, offset_y: float = 0.0,
) -> tuple[Box, ...]:
    """Keep recognizer glyph geometry so stacked text can be assigned by baseline."""
    geometry = _aligned_character_geometry(text, details)
    if geometry is None:
        return ()
    _, boxes = geometry
    return tuple((
        round(left * scale + offset_x), round(top * scale + offset_y),
        round(right * scale + offset_x), round(bottom * scale + offset_y),
    ) for left, top, right, bottom in boxes)


def _aligned_character_geometry(
    text: str, details: list[object],
) -> tuple[tuple[float, ...], tuple[tuple[float, float, float, float], ...]] | None:
    """Align glyph boxes while interpolating positions for unboxed separators."""
    if len(details) < 2:
        return None
    polygons = cast(list[list[list[float]]], details[0])
    characters = list(cast(list[str], details[1]))
    if len(polygons) != len(characters):
        return None
    text_glyphs = [(index, character) for index, character in enumerate(text)
                   if not character.isspace()]
    detail_glyphs = [(index, character) for index, character in enumerate(characters)
                     if not character.isspace()]
    if (not text_glyphs or [character for _, character in text_glyphs]
            != [character for _, character in detail_glyphs]):
        return None
    if text[0].isspace() or text[-1].isspace():
        return None

    centers: list[float | None] = [None] * len(text)
    boxes: list[tuple[float, float, float, float] | None] = [None] * len(text)
    for (text_index, _), (detail_index, _) in zip(text_glyphs, detail_glyphs, strict=True):
        polygon = polygons[detail_index]
        if not polygon:
            return None
        xs = [point[0] for point in polygon]
        ys = [point[1] for point in polygon]
        glyph_centers = sum(point[0] for point in polygon) / len(polygon)
        glyph_box = (min(xs), min(ys), max(xs), max(ys))
        centers[text_index] = glyph_centers
        boxes[text_index] = glyph_box

    visible = [index for index, _ in text_glyphs]
    for left_index, right_index in zip(visible, visible[1:], strict=False):
        gap = right_index - left_index - 1
        if gap <= 0:
            continue
        left_center = cast(float, centers[left_index])
        right_center = cast(float, centers[right_index])
        left_box = cast(tuple[float, float, float, float], boxes[left_index])
        right_box = cast(tuple[float, float, float, float], boxes[right_index])
        top = min(left_box[1], right_box[1])
        bottom = max(left_box[3], right_box[3])
        for offset in range(1, gap + 1):
            index = left_index + offset
            center = left_center + (right_center - left_center) * offset / (gap + 1)
            centers[index] = center
            boxes[index] = (center, top, center, bottom)

    if any(center is None for center in centers) or any(box is None for box in boxes):
        return None
    return (
        tuple(cast(float, center) for center in centers),
        tuple(cast(tuple[float, float, float, float], box) for box in boxes),
    )


def image_text(path: Path) -> tuple[TextSpan, ...] | None:
    """Return None only when the optional OCR dependency is unavailable."""
    engine = _ocr_engine()
    if engine is None:
        return None
    rgb = page_rgb(path)
    result, _ = _ocr_call(engine, rgb, return_word_box=True, return_single_char_box=True)
    spans = []
    for corners, text, confidence, *details in result or []:
        xs = [point[0] for point in corners]
        ys = [point[1] for point in corners]
        box = (round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys)))
        word, score = str(text), float(confidence)
        if (len(word) == 1 and "\u3400" <= word <= "\u9fff"
                and MIN_TEXT_SPAN_CONFIDENCE <= score < 0.9):
            crop = ImageOps.expand(rgb.crop(box), border=round((box[3] - box[1]) / 2),
                                   fill="white")
            refined, _ = _ocr_call(engine, crop, use_det=False, use_cls=False)
            if refined:
                candidate, confidence = str(refined[0][0]).strip(), float(refined[0][1])
                if len(candidate) == 1 and "\u3400" <= candidate <= "\u9fff" and confidence >= 0.95:
                    word, score = candidate, confidence
        spans.append(
            TextSpan(
                word, box, score, _character_centers(word, details), (),
                _character_boxes(word, details),
            )
        )
    return tuple(spans)


def image_annotation_text(path: Path, rows: tuple[Box, ...]) -> tuple[TextSpan, ...] | None:
    """Read small above-note words in local crops without whole-page OCR downscaling.

    These are candidates only. The decoration recognizer must corroborate vocabulary,
    confidence and note/row ownership before any candidate becomes JPS notation.
    """
    engine = _ocr_engine()
    if engine is None:
        return None
    rgb = page_rgb(path)
    gray = rgb.convert("L")
    # Repeated marks can have identical OCR input at different page positions.
    # Cache only the reading. Each occurrence keeps its own source box.
    readings: dict[tuple[int, tuple[int, int], bytes], tuple[tuple[str, float], ...]] = {}
    remaining = 4 * 1024 * 1024
    spans: list[TextSpan] = []
    seen: set[Box] = set()
    for row in rows:
        height = row[3] - row[1]
        top = max(0, round(row[1] - height * 2.3))
        bottom = max(top, round(row[1] - height * 0.15))
        if bottom <= top:
            continue
        left = max(0, round(row[0] - height * 1.4))
        right = min(rgb.width, round(row[2] + height))
        components = sorted(connected_components(gray.crop((left, top, right, bottom))),
                            key=lambda item: item.box[0])
        groups: list[list[Component]] = []

        for component in components:
            if component.height < max(3, height * 0.24) or component.height > height * 1.4:
                continue
            # Slurs/hairpins can touch the word's crop margin. Their long slender
            # ink must not merge with an adjacent mf/ff into an unreadable text crop.
            if (component.width >= height * 3.5
                    and component.height <= height * 0.9
                    and component.area <= component.width * max(4, height * 0.25)):
                continue
            if (groups
                    and component.box[0] - max(item.box[2] for item in groups[-1]) < height * 0.6
                    and abs(
                        component.box[3] - sum(
                            item.box[3] for item in groups[-1]
                        ) / len(groups[-1])
                    ) <= max(2, height * 0.25)):
                groups[-1].append(component)
            else:
                groups.append([component])
        for group in groups:
            box = (left + min(item.box[0] for item in group),
                   top + min(item.box[1] for item in group),
                   left + max(item.box[2] for item in group),
                   top + max(item.box[3] for item in group))
            center_y = (box[1] + box[3]) / 2
            if (box in seen or box[2] - box[0] > height * 12 or any(
                other != row and other[1] <= center_y <= other[3] + height * 1.25
                and box[2] > other[0] and box[0] < other[2] for other in rows
            )):
                continue
            seen.add(box)
            padding = max(3, round(height * 0.2))
            crop = ImageOps.expand(rgb.crop(box), border=padding, fill="white")
            factor = max(1, min(4, round(40 / max(1, box[3] - box[1]))))
            key = None
            if crop.width * crop.height * 3 <= remaining and len(readings) < 1024:
                key = (factor, crop.size, crop.tobytes())
            words = readings.get(key) if key is not None else None
            if words is None:
                crop = crop.resize((crop.width * factor, crop.height * factor),
                                   Image.Resampling.LANCZOS)
                result, _ = _ocr_call(engine, crop, use_det=False, use_cls=False)
                words = tuple((word, float(confidence)) for value, confidence, *_ in result or []
                              if (word := str(value).strip()))
                if key is not None:
                    readings[key] = words
                    remaining -= len(key[2])
            spans.extend(TextSpan(word, box, score) for word, score in words)
    return tuple(spans)


def image_score_direction_text(
    path: Path, rows: tuple[tuple[Box, tuple[int, ...]], ...],
) -> tuple[TextSpan, ...] | None:
    """Read possible navigation labels below row-ending barlines at local scale."""
    engine = _ocr_engine()
    if engine is None:
        return None
    import numpy as np

    rgb = page_rgb(path)
    spans: list[TextSpan] = []
    seen: set[Box] = set()
    for row_index, (row, barlines) in enumerate(rows):
        if not barlines:
            continue
        height = max(1, row[3] - row[1])
        endpoint = max(barlines)
        left = max(0, round(endpoint - height * 4.2))
        top = max(0, round(row[3] - height * 0.2))
        right = min(rgb.width, round(endpoint + height * 2.2))
        next_top = min((other[0][1] for index, other in enumerate(rows)
                        if index != row_index and other[0][1] >= row[3] - height * 0.25
                        and other[0][0] < right and other[0][2] > left),
                       default=rgb.height)
        bottom = min(
            rgb.height, round(row[3] + height * 6), round(next_top - height * 0.2),
        )
        box = (left, top, right, bottom)
        if box in seen or right <= left or bottom <= top:
            continue
        seen.add(box)
        crop = rgb.crop(box)
        factor = max(1, min(4, round(60 / height)))
        crop = crop.resize(
            (crop.width * factor, crop.height * factor), Image.Resampling.LANCZOS,
        )
        result, _ = _ocr_call(
            engine, np.asarray(crop), return_word_box=True, return_single_char_box=True,
        )
        for corners, value, confidence, *details in result or []:
            word = str(value).strip()
            if not word:
                continue
            xs = [point[0] for point in corners]
            ys = [point[1] for point in corners]
            text_box = (
                round(min(xs) / factor + left), round(min(ys) / factor + top),
                round(max(xs) / factor + left), round(max(ys) / factor + top),
            )
            spans.append(TextSpan(
                word, text_box, float(confidence),
                _character_centers(word, details, 1 / factor, left),
                (), _character_boxes(word, details, 1 / factor, left, top),
            ))
    return tuple(spans)


def _has_faint_strokes(gray: Image.Image, crop: Box) -> bool:
    """Veto a notation-only skip if the dark mask missed coherent light ink."""
    import numpy as np

    # Discount antialiasing next to the verified marks. Compare the remaining
    # strokes to local paper, allowing more JPEG noise on a grainy background.
    band = gray.crop(crop)
    near_mark = np.asarray(band.filter(ImageFilter.MinFilter(3))) < 170
    residual = np.where(near_mark, 255, np.asarray(band))
    paper = int(np.median(residual))
    contrast = min(20, max(6, round(10 * float(residual.std()))))
    return any(
        part.area >= 7
        for part in connected_components(Image.fromarray(residual), threshold=paper - contrast)
    )


def _only_intervoice_rules(
    parts: list[Component], gap_height: int, top: int, bottom: int, note_height: int,
) -> bool:
    """Check a lyric crop against connected ink in the complete inter-voice gap."""
    crosses_gap = False
    isolated_dot = False
    for part in parts:
        if part.box[1] >= bottom or part.box[3] <= top:
            continue
        touches_top = part.box[1] == 0
        touches_bottom = part.box[3] == gap_height
        if ((touches_top or touches_bottom) and part.width <= note_height * 0.5
                and (part.height >= 3 * part.width or part.width <= 2)):
            crosses_gap |= touches_top and touches_bottom
            continue
        if (part.width >= 1.8 * note_height and part.height <= note_height * 0.75
                and part.area <= max(2, round(note_height * 0.15)) * part.width):
            continue  # Thin beam spanning multiple note positions.
        if (not isolated_dot and max(part.width, part.height) <= note_height * 0.25
                and part.area >= part.width * part.height * 0.5):
            isolated_dot = True
            continue
        return False
    return crosses_gap


def image_lyric_text(
    path: Path, rows: tuple[Box, ...], *, small_page: bool, recover_sparse: bool = False,
    row_indices: frozenset[int] | None = None,
    intervoice_gaps: frozenset[int] = frozenset(),
    notation_only: Callable[[int, Image.Image, Box], bool] | None = None,
) -> tuple[TextSpan, ...] | None:
    """Read separate lyric baselines when whole-page OCR merges them.

    `row_indices` restricts the read to those music rows (and the lyric band under each);
    callers that only need one system pass it because each selected row costs its own OCR call.
    `intervoice_gaps` identifies upper rows of grouped voices with no page text in the gap.
    `notation_only` can exclude a band when its ink belongs to the next row.
    """
    engine = _ocr_engine()
    if engine is None:
        return None
    import numpy as np
    from numpy.typing import NDArray

    rgb = page_rgb(path)
    source_gray = rgb.convert("L")
    gray = normalize_recognition_contrast(source_gray)
    if gray is not source_gray:
        rgb = gray.convert("RGB")
    dark = np.asarray(gray) < 170
    width, height = rgb.size
    margin = max(2, round(width * 0.02))
    spans: list[TextSpan] = []
    for index, row in enumerate(rows):
        if row_indices is not None and index not in row_indices:
            continue
        note_height = row[3] - row[1]
        top = row[3] + max(4, round(note_height * 0.4))
        bottom = (rows[index + 1][1] if index + 1 < len(rows) else height) - max(
            6, round(note_height * 0.45)
        )
        if not small_page:
            bottom = min(bottom, row[3] + round(note_height * 4.6))
        if bottom <= top:
            continue
        ink = dark[top:bottom, margin:width - margin].sum(axis=1)
        # A spanning brace must not join two text baselines in a large printed scan.
        active = ink >= max(8, round(width * 0.012),
                            ink.max(initial=0) * 0.12 if not small_page else 0)
        starts = np.flatnonzero(active & ~np.r_[False, active[:-1]])
        ends = np.flatnonzero(active & ~np.r_[active[1:], False]) + 1
        baseline_ranges = [(top + int(start), top + int(end))
                           for start, end in zip(starts, ends, strict=True)
                           if end - start >= max(8, round(note_height * 0.55))]
        if recover_sparse:
            # Recover sparse single-glyph baselines without joining already separated
            # verses. The higher ink threshold above remains authoritative for those.
            sparse = ink >= max(5, round(width * 0.005))
            for gap in (1, 2):
                sparse[gap:-1] |= sparse[:-gap - 1] & sparse[gap + 1:]
            sparse_starts = np.flatnonzero(sparse & ~np.r_[False, sparse[:-1]])
            sparse_ends = np.flatnonzero(sparse & ~np.r_[sparse[1:], False]) + 1
            for start, end in zip(sparse_starts, sparse_ends, strict=True):
                low, high = top + int(start), top + int(end)
                if not max(8, note_height * 0.55) <= high - low <= note_height * 1.8:
                    continue
                overlaps = [(a, b) for a, b in baseline_ranges if low < b and high > a]
                if not overlaps or (len(overlaps) == 1
                                    and overlaps[0][1] - overlaps[0][0] < note_height * 1.1
                                    and ink[int(start):int(end)].max(initial=0)
                                    < note_height * 2.5):
                    baseline_ranges = [band for band in baseline_ranges if band not in overlaps]
                    baseline_ranges.append((low, high))
        gap_parts = []
        gap_top = row[3] - 1
        gap_height = 0
        if baseline_ranges and index in intervoice_gaps and index + 1 < len(rows):
            gap_height = rows[index + 1][1] + 1 - gap_top
            if 2 < gap_height <= 2 + 2.5 * note_height:
                gap_parts = connected_components(gray.crop(
                    (margin, gap_top, width - margin, gap_top + gap_height),
                ), threshold=170)
        baseline_ranges.sort()
        row_start = len(spans)
        for low, high in baseline_ranges:
            padding = 2 if small_page else max(2, round(note_height * 0.1))
            sparse_band = (recover_sparse
                           and ink[low - top:high - top].max(initial=0) < note_height * 2.5)
            if sparse_band and high - low < note_height * 1.1:
                padding = max(padding, round(note_height * 0.3))
            crop_top = max(0, low - padding)
            crop_bottom = min(height, high + padding)
            band = (margin, crop_top, width - margin, crop_bottom)
            rules_only = bool(gap_parts) and _only_intervoice_rules(
                gap_parts, gap_height, crop_top - gap_top, crop_bottom - gap_top, note_height,
            )
            if rules_only or (notation_only is not None and notation_only(index, gray, band)):
                if not _has_faint_strokes(gray, band):
                    continue
            glyph_parts = [part for part in connected_components(
                gray.crop((margin, crop_top, width - margin, crop_bottom)),
            ) if part.height >= note_height * 0.5
                and note_height * 0.25 <= part.width <= part.height * 6] if sparse_band else []
            crop_left, crop_right = margin, width - margin
            if glyph_parts:
                crop_left = max(margin, margin + min(part.box[0] for part in glyph_parts)
                                - note_height)
                crop_right = min(width - margin,
                                 margin + max(part.box[2] for part in glyph_parts) + note_height)
            crop = rgb.crop((margin, crop_top, width - margin, crop_bottom))
            factor = 2 if small_page else 1
            crop = crop.resize((crop.width * factor, crop.height * factor),
                               Image.Resampling.LANCZOS)
            result, _ = _ocr_call(
                engine, np.asarray(crop), return_word_box=True, return_single_char_box=True,
            )
            glyph_columns: list[tuple[int, int]] = []
            for part in sorted(glyph_parts, key=lambda item: item.box[0]):
                part_left, _, part_right, _ = part.box
                if (glyph_columns and part_left - glyph_columns[-1][1] <= note_height * 0.2
                        and part_right - glyph_columns[-1][0] <= note_height * 1.8):
                    glyph_columns[-1] = (
                        glyph_columns[-1][0], max(part_right, glyph_columns[-1][1]),
                    )
                else:
                    glyph_columns.append((part_left, part_right))
            count = sum("\u3400" <= char <= "\u9fff"
                        for item in result or [] for char in str(item[1]))
            if count and glyph_columns and count != len(glyph_columns):
                tight = rgb.crop((crop_left, crop_top, crop_right, crop_bottom))
                tight = tight.resize((tight.width * factor, tight.height * factor),
                                     Image.Resampling.LANCZOS)
                recovered, _ = _ocr_call(
                    engine, np.asarray(tight), return_word_box=True, return_single_char_box=True,
                )
                recovered_count = sum("\u3400" <= char <= "\u9fff"
                                      for item in recovered or [] for char in str(item[1]))
                if recovered_count == len(glyph_columns) and all(
                    float(item[2]) >= MIN_TEXT_SPAN_CONFIDENCE for item in recovered or []
                    if any("\u3400" <= char <= "\u9fff" for char in str(item[1]))
                ):
                    result = recovered
                else:
                    crop_left = margin
            else:
                crop_left = margin
            band_start = len(spans)
            for corners, value, confidence, *details in sorted(
                result or [], key=lambda item: min(point[0] for point in item[0])
            ):
                word = str(value).strip()
                xs = [point[0] / factor + crop_left for point in corners]
                ys = [point[1] / factor + crop_top for point in corners]
                box = (round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys)))
                centers = _character_centers(word, details, 1 / factor, crop_left)
                overlap_trimmed = False
                if (not small_page and len(spans) > band_start
                        and centers and spans[-1].character_centers
                        and "\u3400" <= word[0] <= "\u9fff"
                        and box[0] < spans[-1].box[2]
                        and 0 <= centers[0] - spans[-1].character_centers[-1]
                        < note_height * 0.8):
                    # Overlapping detections can read the previous glyph's tail twice.
                    word, centers = word[1:], centers[1:]
                    overlap_trimmed = True
                    if not word:
                        continue
                glyphs: list[tuple[int, int]] = []
                if any("\u3400" <= character <= "\u9fff" for character in word):
                    columns: NDArray[np.bool_] = np.asarray(
                        dark[box[1]:box[3], box[0]:box[2]].any(axis=0), dtype=np.bool_
                    )
                    starts = np.flatnonzero(columns & ~np.r_[False, columns[:-1]])
                    ends = np.flatnonzero(columns & ~np.r_[columns[1:], False]) + 1
                    for left, right in zip(starts, ends, strict=True):
                        if glyphs and (
                            left - glyphs[-1][1] <= 2
                            and right - glyphs[-1][0] <= (box[3] - box[1]) * 1.2
                        ):
                            glyphs[-1] = (glyphs[-1][0], int(right))
                        else:
                            glyphs.append((int(left), int(right)))
                    glyphs = [
                        pair for pair in glyphs
                        if pair[1] - pair[0] >= (box[3] - box[1]) * 0.4
                    ]
                    if (
                        not overlap_trimmed and len(word) > 1
                        and len(spans) > band_start
                        and len(glyphs) == len(word) - 1
                        and len(starts) > 0
                        and box[0] < spans[-1].box[2]
                        and ends[0] - starts[0] < (box[3] - box[1]) * 0.4
                        and box[0] + ends[0] <= spans[-1].box[2] + 2
                    ):
                        word = word[1:]
                centers = (
                    tuple(box[0] + (left + right) / 2 for left, right in glyphs)
                    if not overlap_trimmed and len(glyphs) == len(word) else centers
                )
                chinese = [index for index, char in enumerate(word)
                           if "\u3400" <= char <= "\u9fff"]
                if (recover_sparse and not overlap_trimmed and len(glyphs) == len(chinese)
                        and all("\u3400" <= char <= "\u9fff" or char in "，。！？、,.!?；;：:"
                                for char in word)):
                    positions = dict(zip(chinese, (box[0] + (a + b) / 2 for a, b in glyphs),
                                         strict=True))
                    centers = tuple(positions.get(index, centers[index] if len(centers) == len(word)
                                                  else (box[0] + box[2]) / 2)
                                    for index in range(len(word)))
                spans.append(TextSpan(
                    word,
                    box,
                    float(confidence),
                    centers,
                    (), _character_boxes(word, details, 1 / factor, crop_left, crop_top),
                ))
        if not small_page and any(
            any("\u3400" <= char <= "\u9fff" for char in span.text)
            for span in spans[row_start:]
        ):
            components = [Component(
                (mark.box[0] + margin, mark.box[1] + top,
                 mark.box[2] + margin, mark.box[3] + top), mark.area,
            ) for mark in connected_components(gray.crop((margin, top, width - margin, bottom)))]
            for mark in components:
                if (note_height * 0.5 <= mark.width <= note_height * 1.5
                        and mark.height <= note_height * 0.2
                        and any(start <= mark.center_y <= end for start, end in baseline_ranges)
                        and not any(span.box[0] <= (mark.box[0] + mark.box[2]) / 2 <= span.box[2]
                                    for span in spans[row_start:])):
                    following = next((span for span in sorted(spans[row_start:],
                                                             key=lambda item: item.box[0])
                                      if 0 < span.box[0] - mark.box[2] <= note_height
                                      and abs(span.center_y - mark.center_y) <= note_height * 0.5
                                      and "\u3400" <= span.text[0] <= "\u9fff"), None)
                    if following is not None:
                        crop = rgb.crop((mark.box[0], following.box[1],
                                         following.box[2], following.box[3]))
                        crop = ImageOps.expand(crop, border=round(note_height * 0.15), fill="white")
                        result, _ = _ocr_call(engine, np.asarray(crop), use_det=False,
                                              use_cls=False)
                        if (result
                                and str(result[0][0]).strip().startswith("一" + following.text[0])
                                and float(result[0][1]) >= 0.95):
                            spans.append(TextSpan("一", mark.box, float(result[0][1])))
            shared = _shared_lyric_text(gray, components, baseline_ranges, note_height)
            for span in shared:
                spans[row_start:] = [old for old in spans[row_start:]
                                     if old.center_x < span.box[0]]
                spans.append(span)
    return tuple(spans)


def _shared_lyric_text(
    gray: Image.Image, components: list[Component], bands: list[tuple[int, int]],
    height: int,
) -> tuple[TextSpan, ...]:
    """A closing brace explicitly shares its right-hand syllable between two verses."""
    if len(bands) != 2:
        return ()
    stems = [mark for mark in components if height * 0.8 <= mark.height <= height * 1.5
             and mark.width <= height * 0.5]
    for upper in stems:
        for lower in stems:
            if not (0 <= lower.box[1] - upper.box[3] <= max(3, height * 0.1)
                    and abs(upper.box[0] - lower.box[0]) <= height * 0.1):
                continue
            brace = Component((min(upper.box[0], lower.box[0]), upper.box[1],
                               max(upper.box[2], lower.box[2]), lower.box[3]),
                              upper.area + lower.area)
            bend = vertical_bend(brace, gray)
            if (bend is None or abs(bend) < max(1.25, brace.width * 0.15)
                    or abs(brace.box[1] - bands[0][0]) > height * 0.5
                    or abs(brace.box[3] - bands[1][1]) > height * 0.5):
                continue
            left = brace.box[2] + 2
            top = max(0, round(brace.center_y - height * 0.75))
            crop = gray.crop((left, top, left + round(height * 1.8),
                              round(brace.center_y + height * 0.75)))
            ink_box = crop.point(lambda value: 255 if value < 160 else 0).getbbox()
            if ink_box is None:
                continue
            box = (left + ink_box[0], top + ink_box[1], left + ink_box[2], top + ink_box[3])
            reading = image_digit(gray, box, "".join(map(chr, range(0x3400, 0xA000))))
            if reading is not None and reading[1] >= 0.95:
                return (TextSpan(reading[0], box, reading[1], (),
                                 tuple((start + end) / 2 for start, end in bands)),)
    return ()


# Store immutable recognizer readings. Digit acceptance can differ between callers.
# Retain the engine while its address is used as a key.
_DIGIT_CACHE_BYTES = 12 * 1024 * 1024
_DIGIT_CACHE_ENTRIES = 1024


@dataclass(slots=True)
class _DigitReads:
    entries: dict[
        tuple[int, tuple[int, int], bytes], tuple[object, tuple[str, float] | None]
    ] = field(default_factory=dict)
    crop_bytes: int = 0


_digit_reads: ContextVar[_DigitReads | None] = ContextVar("_digit_reads", default=None)


@contextmanager
def page_digit_ocr_cache() -> Iterator[None]:
    token = _digit_reads.set(_DigitReads())
    try:
        yield
    finally:
        _digit_reads.reset(token)


def _read_padded_digit(engine: object, padded: Image.Image) -> tuple[str, float] | None:
    import numpy as np

    cache = _digit_reads.get()
    key = None
    crop_bytes = padded.width * padded.height * 3  # The caller pads an RGB crop.
    if cache is not None and crop_bytes <= _DIGIT_CACHE_BYTES:
        key = (id(engine), padded.size, padded.tobytes())
        if key in cache.entries:
            return cache.entries[key][1]

    result, _ = _ocr_call(engine, np.asarray(padded), use_det=False, use_cls=False)
    reading = (str(result[0][0]).strip(), float(result[0][1])) if result else None
    if key is not None and cache is not None:
        while (cache.crop_bytes + crop_bytes > _DIGIT_CACHE_BYTES
               or len(cache.entries) >= _DIGIT_CACHE_ENTRIES):
            oldest = next(iter(cache.entries))
            del cache.entries[oldest]
            cache.crop_bytes -= len(oldest[2])
        cache.entries[key] = (engine, reading)
        cache.crop_bytes += crop_bytes
    return reading


def image_digit(
    gray: Image.Image, box: Box, allowed_digits: str = "01234567",
    *, tight_padding: bool = False,
) -> tuple[str, float] | None:
    """Read an isolated printed digit without relying on a particular glyph asset."""
    engine = _ocr_engine()
    if engine is None:
        return None
    crop = gray.crop(box).convert("RGB")
    if tight_padding:
        padded = ImageOps.expand(crop, border=round(crop.height * 0.2), fill="white")
    else:
        side = round(max(crop.size) * 1.4)
        padded = Image.new("RGB", (side, side), "white")
        padded.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
    reading = _read_padded_digit(engine, padded)
    if reading is None:
        return None
    digit, confidence = reading
    if len(digit) == 1 and digit in allowed_digits and confidence >= (
        0.50 if digit == "0" else 0.90
    ):
        return digit, confidence
    return None


def music_characters(
    gray: Image.Image, box: Box, padding_ratios: tuple[float, ...] = (0.2, 0.3),
) -> tuple[tuple[str, float, float], ...]:
    """Read row characters with their own confidence and source-space horizontal center."""
    engine = _ocr_engine()
    if engine is None:
        return ()
    import numpy as np

    crop = gray.crop(box)
    found: list[tuple[str, float, float]] = []
    # Context padding changes CTC segmentation; corroborate each reading against glyph ink.
    for ratio in padding_ratios:
        border = max(2, round(crop.height * ratio))
        padded = ImageOps.expand(crop, border=border, fill="white")
        padded = padded.resize((padded.width * 2, padded.height * 2), Image.Resampling.LANCZOS)
        result, _ = _ocr_call(
            engine, np.asarray(padded.convert("RGB")), use_cls=False, return_word_box=True,
            return_single_char_box=True,
        )
        for _, value, _, *details in result or []:
            word = str(value).strip()
            if (len(details) < 3
                    or any(char not in "01234567.()-|" and not char.isspace() for char in word)):
                continue
            characters = cast(list[str], details[1])
            character_scores = cast(list[float], details[2])
            if len(characters) != len(character_scores):
                continue
            centers = _character_centers(word, details, 0.5, box[0] - border)
            if len(centers) != len(word):
                continue
            glyph_word = "".join(char for char in word if not char.isspace())
            glyph_scores = [float(score) for char, score in zip(
                characters, character_scores, strict=True,
            ) if not char.isspace()]
            glyph_centers = [center for char, center in zip(word, centers, strict=True)
                             if not char.isspace()]
            if not (len(glyph_word) == len(glyph_scores) == len(glyph_centers)):
                continue
            found.extend((char, score, center)
                         for char, score, center in zip(
                             glyph_word, glyph_scores, glyph_centers, strict=True,
                         )
                         if char in "01234567" and score >= (0.5 if char == "0" else 0.9))
    return tuple(sorted(found, key=lambda item: item[2]))


def pdf_text(
    path: Path, *, rotated_pages: frozenset[int] = frozenset(),
) -> tuple[tuple[TextSpan, ...], ...]:
    """Read selectable words in the visible crop, in raster coordinates."""
    result = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", "-cropbox", "-bbox-layout", str(path), "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=True,
    )
    root = ElementTree.fromstring(result.stdout)
    pages = []
    for number, page in enumerate(root.iter(f"{_XHTML}page"), 1):
        width = float(page.attrib["width"])
        height = float(page.attrib["height"])
        # Poppler emits rotated word coordinates with unrotated page dimensions.
        if number in rotated_pages:
            width, height = height, width
        spans = []
        for word in page.iter(f"{_XHTML}word"):
            value = "".join(word.itertext()).strip()
            if not value:
                continue
            left, top, right, bottom = (
                float(word.attrib[key])
                for key in ("xMin", "yMin", "xMax", "yMax")
            )
            # Normalized fractions are mapped to the raster page once its size is known.
            spans.append(
                TextSpan(
                    value,
                    (
                        round(left / width * 1_000_000),
                        round(top / height * 1_000_000),
                        round(right / width * 1_000_000),
                        round(bottom / height * 1_000_000),
                    ),
                    1.0,
                )
            )
        pages.append(tuple(spans))
    return tuple(pages)


def scale_pdf_text(spans: tuple[TextSpan, ...], width: int, height: int) -> tuple[TextSpan, ...]:
    return tuple(
        TextSpan(
            span.text,
            (
                round(span.box[0] * width / 1_000_000),
                round(span.box[1] * height / 1_000_000),
                round(span.box[2] * width / 1_000_000),
                round(span.box[3] * height / 1_000_000),
            ),
            span.confidence,
        )
        for span in spans
    )


def _text_key(value: str) -> str:
    """Normalize whitespace for comparison without changing punctuation or output."""
    return "".join(character for character in normalize("NFC", value) if not character.isspace())


def _span_order(
    span: TextSpan,
) -> tuple[int, int, int, int, str, float, tuple[float, ...], tuple[float, ...],
           tuple[Box, ...]]:
    left, top, right, bottom = span.box
    return (
        top, left, bottom, right, span.text, -_confidence_rank(span),
        span.character_centers, span.lyric_baselines, span.character_boxes,
    )


def _overlaps_text_region(first: TextSpan, second: TextSpan) -> bool:
    """Require a shared baseline and overlap across at least half of each smaller axis."""
    first_left, first_top, first_right, first_bottom = first.box
    second_left, second_top, second_right, second_bottom = second.box
    first_width, second_width = first_right - first_left, second_right - second_left
    first_height, second_height = first_bottom - first_top, second_bottom - second_top
    if min(first_width, second_width, first_height, second_height) <= 0:
        return False
    horizontal = max(0, min(first_right, second_right) - max(first_left, second_left))
    vertical = max(0, min(first_bottom, second_bottom) - max(first_top, second_top))
    return horizontal * 2 >= min(first_width, second_width) and vertical * 2 >= min(
        first_height, second_height,
    )


def _ocr_character_overlaps_native(candidate: TextSpan, native: TextSpan) -> bool:
    """Use OCR character positions when a word box only clips a native glyph edge."""
    if len(candidate.character_centers) != len(candidate.text) or not candidate.text:
        return False
    vertical = max(0, min(candidate.box[3], native.box[3])
                   - max(candidate.box[1], native.box[1]))
    if vertical * 2 < min(candidate.height, native.height):
        return False
    return any(native.box[0] <= center < native.box[2]
               for center in candidate.character_centers)


def _confidence_rank(span: TextSpan) -> float:
    return span.confidence if isfinite(span.confidence) else float("-inf")


def _deduplicate_native(spans: tuple[TextSpan, ...]) -> list[TextSpan]:
    """Collapse repeated native words only when both text and boxes overlap."""
    unique: list[TextSpan] = []
    for candidate in sorted(spans, key=_span_order):
        key = _text_key(candidate.text)
        if key and any(
            key == _text_key(existing.text) and _overlaps_text_region(candidate, existing)
            for existing in unique
        ):
            continue
        unique.append(candidate)
    return unique


def _covered_ocr_reading(
    candidate: TextSpan, native: tuple[TextSpan, ...],
) -> tuple[bool, str]:
    """Return the OCR characters whose centers fall inside associated native boxes."""
    if len(candidate.character_centers) != len(candidate.text) or not candidate.text:
        return False, ""
    covered = [
        index for index, center in enumerate(candidate.character_centers)
        if any(span.box[0] <= center < span.box[2] for span in native)
    ]
    return True, "".join(candidate.text[index] for index in covered)


def _prefer_ocr_spans(spans: list[TextSpan], candidate: TextSpan) -> None:
    """Avoid duplicate OCR detections while preserving distinct overlapping readings."""
    candidate_key = _text_key(candidate.text)
    for index, existing in enumerate(spans):
        if not _overlaps_text_region(candidate, existing):
            continue
        existing_key = _text_key(existing.text)
        if not candidate_key or not existing_key:
            continue
        if existing_key == candidate_key:
            if _confidence_rank(candidate) > _confidence_rank(existing):
                spans[index] = candidate
            return
        if existing_key in candidate_key:
            spans[index] = candidate
            return
        if candidate_key in existing_key:
            return
    spans.append(candidate)


def merge_text(
    native: tuple[TextSpan, ...], ocr: tuple[TextSpan, ...]
) -> TextMergeResult:
    """Resolve overlapping PDF/OCR text by reading agreement and line geometry."""
    remaining_native = _deduplicate_native(native)
    selected_ocr: list[TextSpan] = []
    conflicts: list[TextMergeConflict] = []

    for candidate in sorted(ocr, key=_span_order):
        associated = tuple(
            span for span in remaining_native if (
                _overlaps_text_region(span, candidate)
                or _ocr_character_overlaps_native(candidate, span)
            )
        )
        if not associated:
            _prefer_ocr_spans(selected_ocr, candidate)
            continue

        ordered_native = tuple(sorted(associated, key=_span_order))
        native_key = _text_key("".join(span.text for span in ordered_native))
        ocr_key = _text_key(candidate.text)
        if not ocr_key:
            continue
        if not native_key:
            _prefer_ocr_spans(selected_ocr, candidate)
            continue
        if native_key == ocr_key:
            continue
        if ocr_key in native_key:
            # A shorter raster reading cannot replace the complete native phrase.
            continue
        if candidate.confidence < MIN_TEXT_SPAN_CONFIDENCE:
            conflicts.append(TextMergeConflict(ordered_native, candidate))
            continue

        centers_available, covered_reading = _covered_ocr_reading(candidate, ordered_native)
        if centers_available:
            if _text_key(covered_reading) == native_key:
                remaining_native = [
                    span for span in remaining_native if span not in ordered_native
                ]
                _prefer_ocr_spans(selected_ocr, candidate)
                continue
        elif native_key in ocr_key:
            remaining_native = [
                span for span in remaining_native if span not in ordered_native
            ]
            _prefer_ocr_spans(selected_ocr, candidate)
            continue

        conflicts.append(TextMergeConflict(ordered_native, candidate))

    merged = (*remaining_native, *selected_ocr)
    return TextMergeResult(
        tuple(sorted(merged, key=_span_order)),
        tuple(conflicts),
        native,
        ocr,
    )

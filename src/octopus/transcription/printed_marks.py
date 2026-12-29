"""Recover detached breath and navigation signs directly from a row's print."""

from __future__ import annotations

from dataclasses import replace
from statistics import median

from PIL import Image, ImageDraw, ImageOps

from .components import Box, Component, connected_components
from .marks import row_sustains
from .observations import MusicRow, PageObservation
from .text import TextSpan


def _center(box: Box) -> float:
    return (box[0] + box[2]) / 2


def _breath(tile: Image.Image) -> bool:
    """Require two separate arms narrowing into a centered point."""
    w, h = tile.size
    if w < 4 or h < 5 or not 0.43 <= w / h <= 1.12:
        return False
    pixels = tile.tobytes()
    rows = [[x for x in range(w) if pixels[y * w + x] < 200] for y in range(h)]
    if (not all(rows) or len(rows[0]) > w * 0.8
            or any(len(row) > max(4, w * 0.68) for row in rows)):
        return False
    widths = [row[-1] - row[0] + 1 for row in rows]
    third = max(2, h // 3)
    return (
        sum(widths[i] - len(rows[i]) >= max(1, w * 0.2) and widths[i] >= w * 0.7
            for i in range(third + 1)) >= 2
        and widths[-1] <= max(2, w * 0.6)
        and abs(rows[-1][0] + rows[-1][-1] + 1 - w) <= w * 0.44
        and max(widths[:third]) - min(widths[-third:]) >= w * 0.4
        and all(width <= widths[third] + 1 for width in widths[third + 1:])
    )


def _navigation(tile: Image.Image, dots: list[Component], part: Component) -> str | None:
    """A coda encloses four spaces. A segno has opposed curls and a diagonal slash."""
    w, h = tile.size
    if min(w, h) < 8 or not 0.56 <= w / h <= 1.25:
        return None
    # Bound the flood fill and point list while keeping source units for detached dots.
    source_w, source_h = w, h
    tile.thumbnail((128, 128))
    w, h = tile.size
    ink = tile.point(lambda v: 255 if v < 180 else 0)
    outside = ImageOps.expand(ink, 1)
    ImageDraw.floodfill(outside, (0, 0), 255)
    holes = [c for c in connected_components(outside) if c.area >= w * h * 0.008]
    pixels = ink.tobytes()
    points = [((i % w + 0.5) / w, (i // w + 0.5) / h)
              for i, value in enumerate(pixels) if value]
    if not 0.14 <= len(points) / (w * h) <= 0.72:
        return None
    if len(holes) in (3, 4):
        quadrants = {(_center(c.box) - 1 > w / 2, c.center_y - 1 > h / 2) for c in holes}
        if (len(quadrants) == len(holes)
                and not any(abs(x - 0.5) > 0.36 and abs(y - 0.5) > 0.36 for x, y in points)
                and max(sum(bool(v) for v in pixels[i::w])
                        for i in range(w // 3, round(w * 2 / 3))) >= h * 0.8
                and max(sum(bool(v) for v in pixels[i * w:(i + 1) * w])
                        for i in range(h // 3, round(h * 2 / 3))) >= w * 0.75):
            return "ty"
    if len(holes) > 3 or not all(
        any(abs(x - u) < 0.14 and abs(y - v) < 0.13 for x, y in points)
        for u, v in ((0.5, 0.5), (0.32, 0.18), (0.68, 0.82), (0.17, 0.84), (0.83, 0.16))
    ):
        return None
    diagonal = {int(y * h) for x, y in points if abs(x + y - 1) < 0.15}
    if len(diagonal) < 0.7 * h:
        return None
    # Printed dots may touch the slash on a coarse scan. In that case require
    # enclosed upper and lower loops and side lobes in the same component.
    if (len(holes) >= 2 and min(c.center_y - 1 for c in holes) < h * 0.36
            and max(c.center_y - 1 for c in holes) > h * 0.64
            and all(any((x - 0.5) * side > 0.31 and abs(y - 0.5) < 0.15
                        for x, y in points) for side in (-1, 1))
            and any(x < 0.3 and y > 0.8 for x, y in points)
            and any(x > 0.7 and y < 0.2 for x, y in points)
            and any(x < 0.2 and y > 0.72 for x, y in points)
            and any(x > 0.8 and y < 0.28 for x, y in points)):
        return "hs"
    if len(diagonal) >= h * 0.88 and all(any(
        0.23 * source_w < (_center(dot.box) - _center(part.box)) * side < 0.66 * source_w
        and 0 < (part.center_y - dot.center_y) * side < source_h * 0.25
        and 0.08 * source_h <= min(dot.width, dot.height)
        and max(dot.width, dot.height) <= source_h * 0.3
        for dot in dots
    ) for side in (-1, 1)):
        return "hs"
    return None


def _owned_text(box: Box, spans: tuple[TextSpan, ...]) -> bool:
    x, y = _center(box), (box[1] + box[3]) / 2
    return any(s.box[0] <= x < s.box[2] and s.box[1] <= y < s.box[3]
               and (any("\u3400" <= ch <= "\u9fff" for ch in s.text)
                    or sum(ch.isalpha() for ch in s.text) >= 2 and s.confidence >= 0.9)
               for s in spans)


def _row_signs(
    gray: Image.Image, row: MusicRow, spans: tuple[TextSpan, ...], ceiling: int = 0,
) -> MusicRow:
    if not row.notes:
        return row
    height = median(n.box[3] - n.box[1] for n in row.notes)
    y = row.box[1]
    top = max(ceiling, round(y - 3.2 * height))
    bottom = min(gray.height, round(y + 0.45 * height))
    if bottom <= top:
        return row
    strip = gray.crop((0, top, gray.width, bottom))
    notes = tuple(n.box for n in row.notes)
    # Use the same stable event order as compilation, including sustain dashes.
    events = sorted((*notes, *row_sustains(notes, row.unresolved_marks)))
    ends = {notes[index] for _, index in row.slurs if index is not None}
    occupied = {n.box for n in row.notes if "hx" in n.decorations}
    occupied.update(row.sustain_breaths)
    breaths: set[int] = set()
    directions = list(row.score_directions)
    regions = list(row.decoration_regions)
    first = row.notes[0]
    for threshold in (180, 200):
        parts = connected_components(strip, threshold=threshold)
        for part in parts:
            left, top_edge, right, bottom_edge = part.box
            box = (left, top + top_edge, right, top + bottom_edge)
            if not top_edge or bottom_edge == strip.height or left == 0 or right == strip.width:
                continue
            x = _center(box)
            if (0.39 * height <= part.height <= 0.94 * height
                    and 0.19 * height <= y - box[1] <= 1.5 * height
                    and 0.43 <= part.width / part.height <= 1.12
                    and _breath(strip.crop(part.box))
                    and not any(left <= x < right and upper <= top + part.center_y < lower
                                for left, upper, right, lower in regions)):
                owner = sum(_center(e) <= x + 0.1 * height for e in events) - 1
                # A high mark over the following attack can close the previous
                # slur. Prefer its endpoint to splitting the next phrase.
                if (owner > 0 and events[owner - 1] in ends and events[owner] not in ends
                        and abs(_center(events[owner]) - x) < height * 0.2
                        and x - events[owner - 1][2] <= height):
                    owner -= 1
                if (owner >= 0 and owner not in breaths and events[owner] not in occupied
                        and events.count(events[owner]) == 1
                        and x - events[owner][2] <= 2.5 * height
                        and (owner + 1 == len(events) or events[owner + 1][0] - x <= 2.5 * height)
                        and not _owned_text(box, spans)):
                    breaths.add(owner)
                    regions.append(box)
            if (threshold != 180 or not 0.7 * height <= part.height <= 1.65 * height
                    or box[3] > y - height * 0.15):
                continue
            bar = min(row.barlines, key=lambda v: abs(v - x), default=None)
            at_bar = bar is not None and abs(bar - x) <= height * 0.47
            if not at_bar and abs(_center(first.box) - x) > height * 0.35:
                continue
            if _owned_text(box, spans):
                continue
            code = _navigation(strip.crop(part.box), parts, part)
            if not code:
                continue
            if at_bar and bar is not None:
                if (bar, code) in directions:
                    continue
                directions.append((bar, code))
            elif code == "hs" and code not in first.decorations:
                first = replace(first, decorations=(*first.decorations, code))
            else:
                continue
            regions.append(box)
    if len(regions) == len(row.decoration_regions):
        return row
    hosts = {events[index] for index in breaths}
    updated = tuple(
        replace(note, decorations=(*note.decorations, "hx"))
        if note.box in hosts and "hx" not in note.decorations else note
        for note in (first, *row.notes[1:])
    )
    dashes = tuple(sorted(set(row.sustain_breaths) | hosts.difference(notes)))
    return replace(row, notes=updated, sustain_breaths=dashes, score_directions=tuple(directions),
                   decoration_regions=tuple(regions))


def attach_printed_signs(gray: Image.Image, page: PageObservation) -> PageObservation:
    rows = []
    for row in page.rows:
        ceiling = max((other.box[3] for other in page.rows
                       if other.box[3] <= row.box[1] and other.box[0] < row.box[2]
                       and other.box[2] > row.box[0]), default=0)
        rows.append(_row_signs(gray, row, page.text_spans, ceiling))
    return replace(page, rows=tuple(rows))

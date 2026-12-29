"""Read small grace groups and repeat-ending frames beside established music rows."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil, floor
from statistics import median
from typing import cast

from PIL import Image, ImageOps

from .components import Box, Component, connected_components
from .glyphs import classify_digit
from .slurs import _left_curve_rise
from .text import image_digit


@dataclass(frozen=True, slots=True)
class GraceGroup:
    host: int
    body: str
    box: Box
    source_boxes: tuple[Box, ...] = field(default=(), compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class EndingSegment:
    box: Box
    opens: bool
    closed: bool
    label: str = ""
    row_head_candidate: bool = False


def _slender_stem_one(gray: Image.Image, component: Component) -> bool:
    """Recognize the narrow, capped stem used by a small printed volta 1."""
    width, height = component.width, component.height
    if height < 12 or width > height * 0.55:
        return False
    pixels = gray.load()
    assert pixels is not None
    left, top, right, bottom = component.box
    row_counts = [
        sum(cast(int, pixels[x, y]) < 160 for x in range(left, right))
        for y in range(top, bottom)
    ]
    if sum(count > 0 for count in row_counts) < height * 0.8:
        return False
    top_rows = row_counts[:ceil(height * 0.3)]
    stem_rows = row_counts[round(height * 0.2):round(height * 0.9)]
    return (
        max(top_rows, default=0) >= max(3, ceil(width * 0.6))
        and sum(count <= max(2, round(width * 0.5)) for count in stem_rows)
        >= len(stem_rows) * 0.75
    )


def _ending_label_digit(gray: Image.Image, component: Component) -> str | None:
    """Read a framed digit; enlarge a visibly narrow one when its first OCR pass is unsure."""
    reading = image_digit(gray, component.box, "0123456789")
    if reading is not None:
        return reading[0]
    shape = classify_digit(
        gray, component, min_score=0.4, allow_ocr=False, grace=True,
    )
    if shape is not None:
        return shape[0]
    if not _slender_stem_one(gray, component):
        return None

    crop = gray.crop(component.box)
    enlarged_readings = []
    for scale in (2, 4):
        enlarged = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
        border = round(enlarged.height * 0.6)
        padded = ImageOps.expand(enlarged, border=border, fill=255)
        match = image_digit(
            padded, (0, 0, padded.width, padded.height), "0123456789", tight_padding=True,
        )
        enlarged_readings.append(match[0] if match is not None else None)
    return "1" if enlarged_readings == ["1", "1"] else None


def _horizontal_rows(
    gray: Image.Image, component: Component, top: int, bottom: int,
) -> list[int]:
    return [
        y for y in range(max(component.box[1], top), min(component.box[3], bottom))
        if sum(_dark(gray, x, y) for x in range(component.box[0], component.box[2]))
        >= component.width * 0.85
    ]


def voice_components(
    components: list[Component], rows: tuple[Box, ...], height: int, gray: Image.Image,
) -> list[Component]:
    """Recover the narrow brace when a horizontal ending frame touches it."""
    found = []
    for component in components:
        left, top, right, bottom = component.box
        if (component.width > height * 3 and component.height > height * 2
                and any(left < box[0] < left + height * 2
                        and top < box[1] < bottom for box in rows)):
            if not any(_horizontal_rows(
                gray, component, floor(box[1] - height * 3.5), ceil(box[1] - height * 0.5),
            ) for box in rows):
                found.append(component)
                continue
            strip = gray.crop((left, top, min(right, left + round(height * 0.8)), bottom))
            brace = max(connected_components(strip), key=lambda item: item.height, default=None)
            if brace is not None and brace.height >= component.height * 0.8:
                found.append(Component(
                    (left + brace.box[0], top + brace.box[1],
                     left + brace.box[2], top + brace.box[3]), brace.area,
                ))
                continue
        found.append(component)
    return found


def _sloped_frame(
    gray: Image.Image, component: Component, height: float,
) -> tuple[int, bool] | None:
    """Verify a long straight roof and measure hooks relative to each end."""
    left, top, right, bottom = component.box
    if component.width < 5 * height or not height * 0.5 <= component.height <= height * 1.5:
        return None
    inset = max(2, round(height * 0.25))
    profile = [next((y for y in range(top, bottom) if _dark(gray, x, y)), bottom)
               for x in range(left + inset, right - inset)]
    if len(profile) < 2:
        return None
    start = round(median(profile[:inset]))
    end = round(median(profile[-inset:]))
    if not 1 <= abs(end - start) <= height * 0.5:
        return None
    slope = (end - start) / (len(profile) - 1)
    if any(abs(y - start - i * slope) > max(2, height * 0.08)
           for i, y in enumerate(profile)):
        return None

    def hook(edge: int, roof: int) -> bool:
        limit = roof + round(height * 0.5)
        return limit <= bottom and all(
            any(_dark(gray, x, y) for x in range(edge, edge + inset))
            for y in range(roof + 1, limit)
        )

    if not hook(left, start):
        return None
    return start, hook(right - inset, end)


def row_endings(
    notes: tuple[Box, ...], barlines: tuple[int, ...], components: list[Component],
    gray: Image.Image, graces: tuple[GraceGroup, ...] = (), *, allow_unhooked: bool = False,
) -> tuple[EndingSegment, ...]:
    """Read straight frames, including a line interrupted by its printed numeric label."""
    height = median(box[3] - box[1] for box in notes)
    top = median(box[1] for box in notes)
    strokes = []
    tilted: set[Box] = set()
    for component in components:
        left, upper, right, bottom = component.box
        if not (
            component.width >= height * 0.9
            and upper <= top - height * 0.5 and bottom >= top - height * 5
            and (component.height <= height * 1.5
                 or component.width > height * 3 and component.height > height * 2)
        ):
            continue
        horizontal = _horizontal_rows(
            gray, component, floor(top - height * 5), ceil(top - height * 0.5),
        )
        if not horizontal or horizontal[-1] - horizontal[0] > max(2, height * 0.12):
            frame = _sloped_frame(gray, component, height)
            if frame is not None:
                roof, closed = frame
                box = (left, roof, right, bottom)
                strokes.append(EndingSegment(box, True, closed))
                tilted.add(box)
            continue
        line_bottom = horizontal[-1] + 1
        corner_bottom = min(bottom, line_bottom + ceil(height * 1.4))
        hooks = [
            sum(any(_dark(gray, x, y) for x in range(start, end))
                for y in range(line_bottom, corner_bottom)) >= max(2, height * 0.2)
            and not (corner_bottom < bottom and any(
                _dark(gray, x, corner_bottom) for x in range(start, end)
            ))
            for start, end in ((left, min(right, left + max(2, round(height * 0.12)))),
                               (max(left, right - max(2, round(height * 0.12))), right))
        ]
        if not any(hooks) and not allow_unhooked:
            continue
        strokes.append(EndingSegment(
            (left, horizontal[0], right, corner_bottom), hooks[0], hooks[1],
        ))
    merged: list[EndingSegment] = []
    gaps: dict[int, tuple[int, int]] = {}
    for stroke in sorted(strokes, key=lambda item: (round(item.box[1] / max(2, height * 0.15)),
                                                   item.box[0])):
        if merged and (
            abs(stroke.box[1] - merged[-1].box[1]) <= max(2, height * 0.12)
            and 0 <= stroke.box[0] - merged[-1].box[2] <= height * 4
            and not merged[-1].closed and not stroke.opens
        ):
            previous = merged.pop()
            gaps[previous.box[0]] = (previous.box[2], stroke.box[0])
            merged.append(EndingSegment(
                (previous.box[0], min(previous.box[1], stroke.box[1]), stroke.box[2],
                 max(previous.box[3], stroke.box[3])), previous.opens, stroke.closed,
            ))
        else:
            merged.append(stroke)
    found = []
    for segment in merged:
        left, upper, right, _ = segment.box
        starts_at_row = -height * 0.3 <= notes[0][0] - left <= height * 1.5
        if top - upper > height * 3 and not starts_at_row:
            continue
        ends_at_row = right >= max((notes[-1][2], *barlines)) - height * 0.5
        if not (
            right - left >= height * 2
            and (starts_at_row or any(abs(x - left) <= height * 0.65 for x in barlines))
            and (ends_at_row or segment.opens and not segment.closed
                 and any(x >= right for x in barlines) or any(
                abs(x - right) <= height * (0.65 if segment.closed else 2.5)
                and not any(right < box[0] < x for box in notes)
                for x in barlines
            ))
        ):
            continue
        label = ""
        if segment.opens:
            # Interpret numeric volta labels only; other text stays in review until
            # ownership is reliable.
            letters = [
                component for component in components
                if (left + height * 0.15 < component.box[0] < min(right, left + height * 4)
                    or left in gaps and gaps[left][0] <= component.box[0]
                    and component.box[2] <= gaps[left][1])
                and upper - height <= component.box[1] < upper + height * 0.6
                and height * 0.4 <= component.height <= height * (1.1 if left in gaps else 1)
                and component.width <= height
                and not any(
                    group.box[0] <= component.box[0] and component.box[2] <= group.box[2]
                    and group.box[1] <= component.box[1] <= group.box[3]
                    for group in graces
                )
            ]
            parts = []
            complete = True
            previous_letter: Component | None = None
            for component in sorted(letters, key=lambda item: item.box[0]):
                if previous_letter is not None and (
                    component.box[0] - previous_letter.box[2] > height * 0.7
                    or abs(component.center_y - previous_letter.center_y) > height * 0.3
                ):
                    break
                digit = _ending_label_digit(gray, component)
                if digit is None:
                    complete = False
                    break
                parts.append(digit)
                punctuation = [
                    mark for mark in components
                    if component.box[2] <= mark.box[0] <= component.box[2] + height * 0.7
                    and component.box[3] - height * 0.5 <= mark.box[1] < component.box[3]
                    and 1 <= mark.width <= height * 0.35
                    and 1 <= mark.height <= height * 0.35
                ]
                if punctuation:
                    parts.append(".")
                previous_letter = component
            label = "".join(parts) if complete else ""
        if segment.box in tilted and not label:
            continue
        starts_on_note = any(abs((box[0] + box[2]) / 2 - left) <= height * 0.75
                             for box in notes)
        ends_on_note = any(abs((box[0] + box[2]) / 2 - right) <= height * 0.75
                           for box in notes)
        ends_on_bar = any(abs(x - right) <= height * 0.65 for x in barlines)
        if not label and not segment.opens and not segment.closed and (
            _left_curve_rise(Component(segment.box, 0), gray, height)
            or starts_at_row and ends_on_note
        ):
            continue
        if not label and starts_on_note and ends_on_note and not ends_on_bar:
            continue
        if segment.opens or segment.closed or starts_at_row:
            found.append(EndingSegment(segment.box, segment.opens, segment.closed, label))
    for index, segment in enumerate(found):
        left, top, right, _ = segment.box
        starts_at_row = -height * 0.3 <= notes[0][0] - left <= height * 1.5
        row_head_candidate = (
            starts_at_row and not segment.opens and segment.closed
            and any(
                other is not segment and other.opens
                and abs(other.box[1] - top) <= max(2, height * 0.2)
                and 0 <= other.box[0] - right <= height * 0.3
                and any(abs(x - right) <= height * 0.65 for x in barlines)
                and any(abs(x - other.box[0]) <= height * 0.65 for x in barlines)
                for other in found
            )
        )
        if row_head_candidate:
            found[index] = EndingSegment(
                segment.box, segment.opens, segment.closed, segment.label, True,
            )
    # Tilt can reverse adjacent openers. Keep the existing lane order for
    # ambiguous row-head frames until their voice and continuation are known.
    if all(frame.opens for frame in found):
        found.sort(key=lambda frame: frame.box[0])
    return tuple(found)


def _dark(gray: Image.Image, x: int, y: int) -> bool:
    return cast(int, gray.getpixel((x, y))) < 170


def _split_grace_component(
    component: Component, gray: Image.Image, height: float,
) -> list[tuple[tuple[Component, ...], Component]]:
    """Split a tall grace compound at its thin horizontal beam."""
    left, top, right, bottom = component.box
    if not height * 0.75 < component.height <= height * 1.8:
        return []
    beam_rows = [
        y for y in range(top + round(height * 0.35), min(bottom, top + round(height * 1.1)))
        if sum(_dark(gray, x, y) for x in range(left, right)) >= component.width * 0.8
    ]
    bands: list[list[int]] = []
    for y in beam_rows:
        if bands and y == bands[-1][-1] + 1:
            bands[-1].append(y)
        else:
            bands.append([y])
    splits = []
    for band in bands:
        if len(band) > max(2, round(height * 0.14)):
            continue
        cut = band[0]
        upper = connected_components(gray.crop((left, top, right, cut)))
        digits = tuple(sorted((Component(
            (left + part.box[0], top + part.box[1], left + part.box[2], top + part.box[3]),
            part.area,
        ) for part in upper if height * 0.35 <= part.height <= height * 0.8),
            key=lambda digit: digit.box[0]))
        if not digits:
            continue
        lower_top = band[-1] + 1
        lower = connected_components(gray.crop((left, lower_top, right, bottom)))
        if not lower:
            continue
        mark = Component((
            left + min(part.box[0] for part in lower),
            lower_top + min(part.box[1] for part in lower),
            left + max(part.box[2] for part in lower),
            lower_top + max(part.box[3] for part in lower),
        ), sum(part.area for part in lower))
        splits.append((digits, mark))
    return splits


def _grace_connector_direction(
    digits: tuple[Component, ...], marks: tuple[Component, ...], gray: Image.Image,
) -> bool | None:
    """Return whether a connector bends rightward only when all evidence agrees."""
    left = digits[0].box[0]
    right = digits[-1].box[2]
    bottom = max(component.box[3] for component in digits)
    small_height = median(component.height for component in digits)
    directions = []
    for mark in marks:
        if not (
            left - small_height * 0.4 <= mark.box[0]
            and mark.box[2] <= right + small_height * 0.4
            and bottom < mark.box[1] < bottom + small_height * 2
            and small_height * 0.3 <= mark.width <= right - left + small_height * 0.8
            and small_height * 0.2 <= mark.height <= small_height * 1.2
        ):
            continue
        beam_bottom = max((
            y for y in range(mark.box[1], min(mark.box[3],
                                             mark.box[1] + round(small_height * 0.3)))
            if sum(_dark(gray, x, y) for x in range(mark.box[0], mark.box[2]))
            >= mark.width * 0.8
        ), default=mark.box[1] - 1)
        centers = []
        for y in (beam_bottom + 1, mark.box[3] - 1):
            xs = [x for x in range(mark.box[0], mark.box[2]) if _dark(gray, x, y)]
            if xs:
                centers.append(sum(xs) / len(xs))
        if len(centers) == 2 and abs(centers[1] - centers[0]) >= max(1, small_height * 0.06):
            directions.append(centers[1] < centers[0])
    if not directions or len(set(directions)) != 1:
        return None
    return directions[0]


def _grace_host(
    notes: tuple[Box, ...], left: int, right: int, post: bool, height: float,
) -> int | None:
    hosts = [
        index for index, box in enumerate(notes)
        if box[2] < left and left - box[2] <= height * 1.5
    ] if post else [
        index for index, box in enumerate(notes)
        if box[0] > right and box[0] - right <= height * 1.5
    ]
    if not hosts:
        return None
    return min(hosts, key=lambda index: abs((notes[index][0] + notes[index][2]) / 2
                                            - (left + right) / 2))


def _joined_grace_dot(gray: Image.Image, mark: Component, digit: Component) -> bool:
    """A small bulge below the beam must narrow again before the connector bends."""
    h = digit.height
    if not (h >= 8 and h * 0.7 <= mark.height <= h and mark.width <= h
            and 0 < mark.box[1] - digit.box[3] <= h * 0.3):
        return False
    left, top, right, _ = mark.box
    widths = [sum(_dark(gray, x, y) for x in range(left, right))
              for y in range(top + 1, top + round(h * 0.5))]
    head = widths[:round(h * 0.2)]
    neck = widths[round(h * 0.2):]
    return (bool(neck) and h * 0.2 <= max(head) <= h * 0.35
            and min(neck) > 0 and median(head) >= median(neck) + 0.5
            and max(neck) <= max(head))


def row_graces(
    notes: tuple[Box, ...], components: list[Component], gray: Image.Image,
) -> tuple[GraceGroup, ...]:
    """Require small digits, an eighth-note beam and a directed grace connector."""
    height = median(box[3] - box[1] for box in notes)
    top = median(box[1] for box in notes)
    candidates: list[tuple[Component, str]] = []
    candidate_sources: dict[Box, Box] = {}
    split_marks: dict[Box, Component] = {}
    for component in components:
        if not top - height * 1.1 <= component.box[1] <= top - height * 0.3:
            continue
        if height * 0.35 <= component.height <= height * 0.75:
            match = classify_digit(gray, component, min_score=0.78, grace=True)
            if match is not None:
                candidates.append((component, match[0]))
                candidate_sources[component.box] = component.box
            continue
        for digits, mark in _split_grace_component(component, gray, height):
            direction = _grace_connector_direction(
                digits, (*components, mark), gray,
            )
            if direction is None or _grace_host(
                notes, digits[0].box[0], digits[-1].box[2], direction, height,
            ) is None:
                continue
            classified = tuple(
                (digit, match[0]) for digit in digits
                if (match := classify_digit(gray, digit, min_score=0.78, grace=True)) is not None
            )
            # A fused lower dot can distort the crop used by OCR. Only use
            # the grace template when the beam, bulge and bend agree.
            if not classified and len(digits) == 1 and _joined_grace_dot(gray, mark, digits[0]):
                shape = classify_digit(gray, digits[0], min_score=0.43, allow_ocr=False, grace=True)
                if shape is not None:
                    classified = ((digits[0], shape[0]),)
            if classified:
                candidates.extend(classified)
                candidate_sources.update({digit.box: component.box for digit, _ in classified})
                split_marks[component.box] = mark
                break
    groups: list[list[tuple[Component, str]]] = []
    for candidate in sorted(candidates, key=lambda pair: pair[0].box[0]):
        component = candidate[0]
        if groups and (
            component.box[0] - groups[-1][-1][0].box[2] <= component.height * 0.55
            and abs(component.box[3] - groups[-1][-1][0].box[3]) <= max(2, height * 0.08)
        ):
            groups[-1].append(candidate)
        else:
            groups.append([candidate])
    found = []
    for group in groups:
        left = group[0][0].box[0]
        right = group[-1][0].box[2]
        bottom = max(component.box[3] for component, _ in group)
        small_height = median(component.height for component, _ in group)
        # The connector bends toward its host; this also excludes isolated annotation digits.
        post = _grace_connector_direction(
            tuple(component for component, _ in group), (*components, *split_marks.values()), gray,
        )
        if post is None:
            continue
        host = _grace_host(notes, left, right, post, height)
        if host is None:
            continue
        body = []
        for component, digit in group:
            center = (component.box[0] + component.box[2]) / 2
            # Sample the digit's central span, wide enough to exclude round octave dots.
            radius = max(component.width * 0.35, small_height * 0.25)
            beam_left = max(0, round(center - radius))
            beam_right = min(gray.width, round(center + radius) + 1)
            beam_rows = [
                y for y in range(bottom + 1, min(gray.height, bottom + round(small_height * 0.65)))
                if sum(_dark(gray, x, y) for x in range(beam_left, beam_right))
                >= (beam_right - beam_left) * 0.85
            ]
            if not beam_rows:
                break
            beams = 1 + sum(b - a > 1 for a, b in zip(beam_rows, beam_rows[1:], strict=False))
            dots = [
                mark for mark in components
                if 1 <= mark.width <= ceil(small_height * 0.35)
                and 1 <= mark.height <= ceil(small_height * 0.35)
                and mark.area >= mark.width * mark.height * 0.45
                and abs((mark.box[0] + mark.box[2]) / 2 - center) <= max(2, component.width * 0.3)
            ]
            above = sum(0 < component.box[1] - mark.box[3] <= small_height for mark in dots)
            below = sum(0 < mark.box[1] - beam_rows[-1] <= small_height for mark in dots)
            # A scan can join a round lower-octave dot to the connector through a thin neck.
            dot_size = ceil(small_height * 0.35)
            for mark in components:
                if not (0 < mark.box[1] - beam_rows[-1] <= small_height
                        and dot_size < mark.height <= small_height * 1.2
                        and abs(mark.box[0] - center) <= small_height * 0.4
                        and mark.box[2] <= right + small_height * 0.4):
                    continue
                head = [sum(_dark(gray, x, y) for x in range(mark.box[0], mark.box[2]))
                        for y in range(mark.box[1], mark.box[1] + dot_size)]
                width = max(head)
                if (small_height * 0.2 <= width <= dot_size
                        and head[0] < width and max(head[-2:]) <= width * 0.5
                        and sum(head) >= width * dot_size * 0.6):
                    below += 1
            connector = split_marks.get(candidate_sources[component.box])
            if (not below and beams == 1 and len(group) == 1 and connector is not None
                    and _joined_grace_dot(gray, connector, component)):
                below = 1
            if above and below:
                break
            body.append(digit + "'" * above + "," * below + "/" * (beams - 1))
        if len(body) != len(group):
            continue
        found.append(GraceGroup(
            host, "[" + ("h" if post else "") + "".join(body) + "]",
            (left, min(component.box[1] for component, _ in group), right,
             min(gray.height, bottom + round(small_height * 2))),
            tuple(dict.fromkeys(candidate_sources[component.box] for component, _ in group)),
        ))
    return tuple(found)

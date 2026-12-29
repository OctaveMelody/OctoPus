"""Associate simple detached octave dots and duration lines with main digits."""

from __future__ import annotations

from math import ceil
from statistics import correlation, linear_regression, median
from typing import cast

from PIL import Image

from . import slurs
from .components import Box, Component, connected_components
from .glyphs import classify_accidental
from .pitch_marks import MarkRejection, PitchMarkCandidate
from .raster import vertical_bend

curve_core_parts = slurs.curve_core_parts
row_slurs = slurs.row_slurs
_left_curve_rise = slurs._left_curve_rise
_faint_curve_bridges = slurs._faint_curve_bridges


# The band past the acceptance window in which a rejected octave dot is still plausible as a mark,
# in digit heights. Measured on this corpus (plan §6 step 4): the printed dots the acceptance window
# rejects sit at median 1.29x, p90 1.70x and at most 1.87x of it. No rule was found that separates
# them from dot-shaped ink, so this value never widens acceptance — it only decides which silent
# losses become review findings (step 5).
OCTAVE_DOT_REACH = 0.8

# Largest octave dot above or below a digit, as a fraction of digit height. See `size_ok` below.
OCTAVE_DOT_MAX = 0.4


def row_sustains(notes: tuple[Box, ...], marks: tuple[Box, ...]) -> tuple[Box, ...]:
    """Share sustain ownership between mark recognition and the JPS compiler."""
    height = median(box[3] - box[1] for box in notes)
    digit_width = median(box[2] - box[0] for box in notes)
    xs = [(box[0] + box[2]) / 2 for box in notes]
    ys = [(box[1] + box[3]) / 2 for box in notes]
    slope, intercept = linear_regression(xs, ys) if len(set(xs)) > 1 else (0, ys[0])
    return tuple(box for box in marks if (
        digit_width * 0.5 <= box[2] - box[0] <= height * 1.5
        and box[2] - box[0] >= (box[3] - box[1]) * 2
        and box[3] - box[1] <= max(4, height * 0.3)
        and box[2] >= min(note[0] for note in notes) - height * 1.5
        and not any(other != box
                    and abs(other[0] - box[0]) <= digit_width * 0.15
                    and abs(other[2] - box[2]) <= digit_width * 0.15
                    and 0 < abs(other[1] - box[1]) <= height * 0.5
                    and other[3] - other[1] <= max(4, height * 0.3)
                    for other in marks)
        and abs((box[1] + box[3]) / 2 - (slope * (box[0] + box[2]) / 2 + intercept))
        <= height * 0.35
    ))


def _accidental_before_note(
    notes: tuple[Box, ...], component: Component, height: float, gray: Image.Image,
) -> bool:
    """Keep a note's prefix accidental from becoming a closing accompaniment bracket."""
    accidental = classify_accidental(gray, component)
    if accidental is None:
        return False
    vertical_tolerance = height * (0.85 if accidental == "$" else 0.5)
    return any(
        0 <= note[0] - component.box[2] <= height * 0.6
        and abs(component.center_y - (note[1] + note[3]) / 2) <= vertical_tolerance
        for note in notes
    )


def row_parentheses(
    notes: tuple[Box, ...], height: float,
    components: list[Component], gray: Image.Image,
) -> tuple[tuple[int, str], ...]:
    """Attach tall curved accompaniment brackets, excluding accidentals and straight bars."""
    found = []
    for component in components:
        if not (height * 0.9 <= component.height <= height * 2.2
                and component.width <= height * 0.65
                and component.area <= component.width * component.height * 0.6
                and not any(box[0] <= (component.box[0] + component.box[2]) / 2 <= box[2]
                            and box[1] <= component.center_y <= box[3] for box in notes)):
            continue
        if _accidental_before_note(notes, component, height, gray):
            continue
        bend = vertical_bend(component, gray)
        if bend is None or abs(bend) < max(1.25, component.width * 0.25):
            continue
        opens = bend < 0
        owners = [
            (index, box[0] - component.box[2] if opens else component.box[0] - box[2])
            for index, box in enumerate(notes)
        ]
        nearby = []
        for index, gap in owners:
            neighbors = notes[max(0, index - 1):index] + notes[index + 1:index + 2]
            spacing = max((abs(box[0] - notes[index][0]) for box in neighbors), default=0)
            if (0 <= gap <= max(height * 1.3, spacing)
                    and abs(component.center_y - (notes[index][1] + notes[index][3]) / 2)
                    <= height * 0.5):
                nearby.append((index, gap))
        if nearby:
            owner = min(nearby, key=lambda item: item[1])[0]
            found.append((owner, "&zkh" if opens else "&ykh"))
    return tuple(found)


def _overlap(left: int, right: int, other_left: int, other_right: int) -> int:
    return max(0, min(right, other_right) - max(left, other_left))


def _inside_fermata_dot(dot: Component, components: list[Component], digit_width: int) -> bool:
    center = (dot.box[0] + dot.box[2]) / 2
    return any(
        mark.box != dot.box
        and mark.width >= digit_width * 0.9
        and mark.width <= digit_width * 2.5
        and mark.box[0] < center < mark.box[2]
        and mark.box[1] <= dot.box[1]
        and mark.box[3] >= dot.box[3]
        for mark in components
    )


def _joined_underline_and_dot(
    note: Box, component: Component, gray: Image.Image, digit_height: int,
    *, allow_short: bool = False,
) -> tuple[int, bool, tuple[float, ...]]:
    """Read a shallow underline blob whose low octave dots touch the stroke."""
    left, _, right, bottom = note
    short = component.width < digit_height * 1.3
    if not (
        (allow_short or not short)
        and component.width >= (right - left) * 0.85
        and component.height <= digit_height * 0.6
        and _overlap(left, right, component.box[0], component.box[2]) >= (right - left) * 0.65
    ):
        return 0, False, ()
    pixels = gray.load()
    assert pixels is not None
    columns = [(x, [y for y in range(component.box[1], component.box[3])
                    if cast(int, pixels[x, y]) < 160])
               for x in range(component.box[0], component.box[2])]
    columns = [(x, ys) for x, ys in columns if ys]
    local_ink = [y for x, ys in columns if left <= x < right for y in ys]
    if not local_ink or not 0 <= min(local_ink) - bottom <= digit_height * 0.5:
        return 0, False, ()
    wide_rows = [
        y for y in range(component.box[1], component.box[3])
        if sum(cast(int, pixels[x, y]) < 160 for x in range(component.box[0], component.box[2]))
        >= component.width * 0.7
    ]
    if not wide_rows:
        return 0, False, ()
    horizontal_rows = []
    for y in range(component.box[1], component.box[3]):
        if (sum(cast(int, pixels[x, y]) < 160
                for x in range(max(left, component.box[0]), min(right, component.box[2])))
                < (right - left) * 0.65):
            continue
        start = component.box[0]
        for x in range(component.box[0], component.box[2] + 1):
            if x < component.box[2] and cast(int, pixels[x, y]) < 160:
                continue
            if x - start >= max(10, round((right - left) * 0.65)):
                horizontal_rows.append(y)
                break
            start = x + 1
    local_rows = set(horizontal_rows)
    minimum_local_run = max(2, round((right - left) * 0.65))
    for y in wide_rows:
        run_start = None
        longest_run = 0
        for x in range(max(left, component.box[0]), min(right, component.box[2])):
            if cast(int, pixels[x, y]) < 210:
                run_start = x if run_start is None else run_start
                longest_run = max(longest_run, x - run_start + 1)
            else:
                run_start = None
        if longest_run >= minimum_local_run:
            local_rows.add(y)
    local_bands: list[list[int]] = []
    for y in sorted(local_rows):
        if not local_bands or y > local_bands[-1][-1] + 1:
            local_bands.append([])
        local_bands[-1].append(y)
    local_centers = tuple((band[0] + band[-1]) / 2 for band in local_bands)
    horizontal_rows = horizontal_rows or wide_rows
    line_count = max(1 + sum(right_y - left_y > 1
                            for left_y, right_y in zip(rows, rows[1:], strict=False))
                     for rows in (wide_rows, horizontal_rows))
    center = (left + right) / 2
    radius = max(4, (right - left) * 0.35)
    # Only ink below the local last tier is a dot; tilted tails and short tiers remain beams.
    dot_rows = {y for x, ys in columns if abs(x - center) <= radius for y in ys
                if y > max(horizontal_rows[-1], wide_rows[-1])}
    has_dot = len(dot_rows) >= 2
    return (0, False, ()) if short and not has_dot else (line_count, has_dot, local_centers)


def _joined_duration_bands(
    note: Box, component: Component, gray: Image.Image, digit_height: int,
    barlines: tuple[int, ...], threshold: int = 160,
) -> list[list[tuple[int, int, int]]] | None:
    """Separate long, thin stroke bands while ignoring bridges between scanned beams."""
    left, _, right, bottom = note
    if not (
        component.width >= digit_height * 1.3
        and not any(component.box[0] < bar < component.box[2] for bar in barlines)
        and component.height <= digit_height * 0.6
        and 0 < component.box[1] - bottom <= digit_height * 0.72
        and _overlap(left, right, component.box[0], component.box[2]) >= (right - left) * 0.65
    ):
        return None
    pixels = gray.load()
    assert pixels is not None
    minimum_stroke_width = max(10, round((right - left) * 0.65))
    stroke_rows: list[tuple[int, int, int]] = []
    spans_component = False
    for y in range(component.box[1], component.box[3]):
        run_start = component.box[0]
        stroke_span = None
        for x in range(component.box[0], component.box[2] + 1):
            if x < component.box[2] and cast(int, pixels[x, y]) < threshold:
                continue
            width = x - run_start
            spans_component |= width >= component.width * 0.7
            if (width >= minimum_stroke_width
                    and _overlap(left, right, run_start, x) >= (right - left) * 0.65):
                stroke_span = (run_start, x)
            run_start = x + 1
        if stroke_span is not None:
            stroke_rows.append((y, *stroke_span))
    bands: list[list[tuple[int, int, int]]] = []
    for stroke in stroke_rows:
        if (not bands or stroke[0] > bands[-1][-1][0] + 1
                or max(stroke[1] - bands[-1][-1][1], bands[-1][-1][2] - stroke[2])
                > digit_height * 0.5):
            bands.append([])
        bands[-1].append(stroke)
    for index in range(len(bands) - 1, 0, -1):
        # A one-row contraction is a ragged stroke edge, not another duration tier.
        if len(bands[index]) == 1 and bands[index][0][0] == bands[index - 1][-1][0] + 1:
            bands[index - 1].extend(bands.pop(index))
    if any(len(band) > max(4, digit_height * 0.17) for band in bands) and threshold == 160:
        # Dark cores can separate beams whose grey scan bridges join at the ordinary cutoff.
        return _joined_duration_bands(note, component, gray, digit_height, barlines, threshold // 2)
    if (not spans_component or not 1 <= len(bands) <= 4
            or any(len(band) > max(4, digit_height * 0.17) for band in bands)):
        return None
    return bands


def _joined_duration_lines(
    note: Box, component: Component, gray: Image.Image, digit_height: int,
    barlines: tuple[int, ...], threshold: int = 160,
) -> int:
    bands = _joined_duration_bands(note, component, gray, digit_height, barlines, threshold)
    return len(bands) if bands is not None else 0


def _dark_core_duration_bands(
    note: Box, component: Component, gray: Image.Image, digit_height: int,
    candidate_band: tuple[int, int],
) -> tuple[tuple[int, int], ...]:
    """Find separated dark horizontal rows inside one validated joined-beam band."""
    left, _, right, bottom = note
    minimum_run = ceil((right - left) * 0.65)
    first = max(bottom + 1, candidate_band[0], component.box[1])
    last = min(bottom + round(digit_height * 0.6), candidate_band[1], component.box[3] - 1)
    if minimum_run <= 0 or last < first:
        return ()
    supported_rows = []
    for y in range(first, last + 1):
        run = longest = 0
        for x in range(left, right):
            if cast(int, gray.getpixel((x, y))) < 80:
                run += 1
                longest = max(longest, run)
            else:
                run = 0
        if longest >= minimum_run:
            supported_rows.append(y)
    groups: list[list[int]] = []
    for y in supported_rows:
        if groups and y == groups[-1][-1] + 1:
            groups[-1].append(y)
        else:
            groups.append([y])
    maximum_thickness = max(4, round(digit_height * 0.17))
    return tuple(
        (rows[0], rows[-1]) for rows in groups
        if 2 <= len(rows) <= maximum_thickness
    )


def _add_duration_band(bands: list[tuple[int, int]], candidate: tuple[int, int]) -> None:
    """Merge overlapping band observations so one physical stroke counts once."""
    first, last = candidate
    index = 0
    while index < len(bands):
        previous_first, previous_last = bands[index]
        if max(first, previous_first) <= min(last, previous_last):
            first = min(first, previous_first)
            last = max(last, previous_last)
            bands.pop(index)
            index = 0
        else:
            index += 1
    bands.append((first, last))


def group_thicknesses(gray: Image.Image, component: Component) -> list[int]:
    """Row thickness of each dark tier group in a flat stroke ([] when the stroke has no structure).

    Paired with `_fused_tier_groups`: a printed tier is thin, so a two-group stroke whose groups are
    both 1-2 rows is a fused pair of underlines, while one fat group is a single smeared tier. The
    fused-tier candidate guessed at that difference and was reverted (plan §11A); this is the
    measurement that decides whether the difference is real.
    """
    left, top = max(0, component.box[0]), max(0, component.box[1])
    right, bottom = min(gray.width - 1, component.box[2]), min(gray.height - 1, component.box[3])
    thicknesses: list[int] = []
    start = 0
    previous = False
    for y in range(top, bottom + 2):
        on = y <= bottom and sum(1 for x in range(left, right + 1)
                                 if cast(int, gray.getpixel((x, y))) < 160) * 2 >= right + 1 - left
        if on and not previous:
            start = y
        elif previous and not on:
            thicknesses.append(y - start)
        previous = on
    return thicknesses


def _digits_covered(digit_boxes: tuple[Box, ...], component: Component) -> int:
    """How many digits of the row a flat stroke's box overlaps.

    The ownership axis the duration candidates keep dying on (plan §11A). Dumped beside every
    dropped stroke because the first reading of the near-miss table was wrong in a way only this
    field could show: the strokes dropped for width are not short underlines that the width limit
    alone rejected — they fail the overlap requirement too. Overlap count also separates a digit's
    own stroke from a neighbour's partial beam, which no extent heuristic managed.
    """
    return sum(1 for box in digit_boxes
               if _overlap(box[0], box[2], component.box[0], component.box[2]) > 0)


def _local_duration_tiers(
    note: Box, gray: Image.Image, digit_height: int, barlines: tuple[int, ...],
    required: int, confirmed_centers: tuple[float, ...] = (),
) -> int:
    """Count joined beam tiers only where their own bands reach the note."""
    left, _, right, bottom = note
    top = min(gray.height, bottom + 1)
    # Joined beams can continue below the first-tier search window. The candidate
    # itself must start nearby and remain compact in _joined_duration_bands.
    lower = min(gray.height, bottom + round(digit_height * 1.32) + 1)
    if lower <= top or right <= left:
        return 0
    minimum_columns = max(2, round((right - left) * 0.12))
    supported_centers: list[float] = []
    for center in confirmed_centers:
        if not any(abs(center - previous) <= max(1, digit_height * 0.1)
                   for previous in supported_centers):
            supported_centers.append(center)
    dark_bands: list[tuple[int, int]] = []
    crop_box = (
        max(0, left - digit_height * 3), top,
        min(gray.width, right + digit_height * 3), lower,
    )
    for component in connected_components(gray.crop(crop_box), 210):
        box = (component.box[0] + crop_box[0], component.box[1] + crop_box[1],
               component.box[2] + crop_box[0], component.box[3] + crop_box[1])
        candidate = Component(box, component.area)
        for threshold in (160, 210):
            joined = _joined_duration_bands(
                note, candidate, gray, digit_height, barlines, threshold,
            )
            if joined is None:
                continue
            for band in joined:
                first, last = band[0][0], band[-1][0]
                for dark_band in _dark_core_duration_bands(
                    note, candidate, gray, digit_height, (first, last),
                ):
                    _add_duration_band(dark_bands, dark_band)
                if any(
                    sum(cast(int, gray.getpixel((x, y))) < 210 for x in range(left, right))
                    >= minimum_columns
                    for y in range(first, last + 1)
                ):
                    center = (first + last) / 2
                    if not any(abs(center - previous) <= max(1, digit_height * 0.1)
                               for previous in supported_centers):
                        supported_centers.append(center)
    confirmed = min(required, len(supported_centers))
    if confirmed >= required:
        return min(4, confirmed)
    return min(4, required, max(confirmed, len(dark_bands)))


def _source_duration_tiers(
    gray: Image.Image, note: Box, barlines: tuple[int, ...], *, threshold: int, gap: int,
) -> list[tuple[int, int, int]]:
    left, top, right, bottom = note
    height = bottom - top
    width = right - left
    start = max(0, left - height)
    stop = min(gray.width, right + height)
    local_bars = tuple(bar for bar in barlines if start < bar < stop)
    pixels = gray.load()
    assert pixels is not None
    bands: list[list[tuple[int, int, int]]] = []
    depth = round(height * (0.75 if threshold == 160 else 0.85))
    for y in range(bottom + 1, min(gray.height, bottom + depth + 1)):
        ink = [cast(int, pixels[x, y]) < threshold for x in range(start, stop)]
        columns = [start + offset for offset, dark in enumerate(ink) if dark]
        if not columns:
            continue
        run_start = columns[0]
        longest: tuple[int, int, int] | None = None
        # Bridge scan dropouts inside a stroke without extending its endpoints.
        for previous, following in zip(columns, (*columns[1:], stop + gap + 1), strict=True):
            if following - previous <= gap + 1:
                continue
            end = previous + 1
            length = end - run_start
            if (length >= max(width, round(height * 0.65))
                    and _overlap(left, right, run_start, end) >= width * 0.75
                    and not any(run_start < bar < end for bar in local_bars)
                    and (longest is None or length > longest[2] - longest[1])):
                longest = (y, run_start, end)
            run_start = following
        if longest is not None:
            if not bands or y > bands[-1][-1][0] + 1:
                bands.append([])
            bands[-1].append(longest)
    return [
        max(band, key=lambda run: run[2] - run[1]) for band in bands
        if len(band) <= max(3, round(height * (0.18 if threshold == 160 else 0.22)))
    ]


def lower_dot_below_double_beam(
    gray: Image.Image, note: Box, components: list[Component], barlines: tuple[int, ...],
) -> Box | None:
    """Locate one detached low dot relative to the lower of two printed strokes."""
    left, top, right, bottom = note
    height = bottom - top
    center = (left + right) / 2
    candidates = [
        part for part in components
        if bottom < part.box[1] <= bottom + height * 1.2
        and abs((part.box[0] + part.box[2]) / 2 - center) <= (right - left) * 0.3
        and max(2, height * 0.15) <= min(part.width, part.height)
        and max(part.width, part.height) <= height * OCTAVE_DOT_MAX
        and min(part.width, part.height) >= max(part.width, part.height) * 0.6
        and part.area >= part.width * part.height * 0.55
    ]
    if len(candidates) != 1:
        return None
    dot = candidates[0].box
    tiers = _source_duration_tiers(gray, note, barlines, threshold=210, gap=1)
    if len(tiers) != 2:
        return None
    (upper, _, _), (lower, start, end) = tiers
    if not (upper - bottom <= height * 0.35 and 1 < lower - upper <= height * 0.5
            and height * 0.2 <= dot[1] - lower <= height * 0.55
            and start <= (dot[0] + dot[2]) / 2 < end):
        return None
    # Avoid detached fragments of a character on the next lyric baseline.
    if any(
        0 <= part.box[1] - dot[3] <= height * 0.3 and part.height >= height * 0.5
        and _overlap(dot[0], dot[2], part.box[0], part.box[2]) > 0
        for part in components
    ):
        return None
    return dot


def has_parallel_duration_tiers(
    gray: Image.Image, note: Box, barlines: tuple[int, ...],
) -> bool:
    """Find a second parallel underline where the first is already recognized."""
    height = note[3] - note[1]
    bottom = note[3]
    tiers = _source_duration_tiers(gray, note, barlines, threshold=160, gap=1)
    return any(
        0 < upper - bottom <= height * 0.4
        and 1 < lower - upper <= height * 0.45
        and _overlap(a, b, c, d) >= max(b - a, d - c) * 0.75
        for (upper, a, b), (lower, c, d) in zip(tiers, tiers[1:], strict=False)
    )

def recover_faint_duration_tier(
    gray: Image.Image, note: Box, barlines: tuple[int, ...], existing: int,
) -> int:
    """Read a nearby faint stroke or a pair of faint parallel tiers."""
    height = note[3] - note[1]
    bottom = note[3]
    tiers = _source_duration_tiers(gray, note, barlines, threshold=210, gap=2 - existing)
    if existing == 0:
        return int(any(0 < y - bottom <= height * 0.35 for y, _, _ in tiers))
    if any(
        0 < upper - bottom <= height * 0.35
        and 1 < lower - upper <= height * 0.6
        # A short secondary beam can cover only part of a longer group.
        # Both strokes already cover this digit. Require the shorter stroke
        # to lie within the longer one when their lengths differ substantially.
        and (_overlap(a, b, c, d) >= max(b - a, d - c) * 0.75
             or (lower - upper <= height * 0.45
                 and _overlap(a, b, c, d) >= min(b - a, d - c) * 0.85))
        for (upper, a, b), (lower, c, d) in zip(tiers, tiers[1:], strict=False)
    ):
        return 2
    return existing



def has_shared_duration_tiers(
    gray: Image.Image, note: Box, peer: Box, barlines: tuple[int, ...],
    *, interrupted: bool = False,
) -> bool:
    """Verify two source tiers through this note and a corroborating neighbor."""
    left, top, right, bottom = note
    peer_left, _, peer_right, peer_bottom = peer
    height = bottom - top
    group_left, group_right = min(left, peer_left), max(right, peer_right)
    gap = max(left, peer_left) - min(right, peer_right)
    if (not 0 <= gap <= height * 1.3
            or abs(peer_bottom - bottom) > height * 0.3
            or any(group_left < bar < group_right for bar in barlines)):
        return False

    start = max(0, group_left - height)
    stop = min(gray.width, group_right + height)
    local_bars = tuple(bar for bar in barlines if start < bar < stop)
    first_row = max(bottom, peer_bottom) + 1
    end_row = min(gray.height, min(bottom, peer_bottom) + round(height * 0.85) + 1)
    pixels = gray.load()
    assert pixels is not None
    threshold = 210 if interrupted else 160
    gap_budget = min(2, max(1, round(height * 0.15))) if interrupted else 0
    bands: list[tuple[int, int]] = []
    for y in range(first_row, end_row):
        run_start = start
        gaps = 0
        for x in range(start, stop + 1):
            if x < stop and cast(int, pixels[x, y]) < threshold:
                continue
            if x > run_start and gaps < gap_budget and any(
                cast(int, pixels[following, y]) < threshold
                for following in range(x + 1, min(stop, x + gap_budget - gaps + 1))
            ):
                gaps += 1
                continue
            if (_overlap(left, right, run_start, x) >= (right - left) * 0.35
                    and _overlap(peer_left, peer_right, run_start, x)
                    >= (peer_right - peer_left) * 0.65
                    and not any(run_start < bar < x for bar in local_bars)):
                if bands and bands[-1][1] == y - 1:
                    bands[-1] = (bands[-1][0], y)
                else:
                    bands.append((y, y))
                break
            run_start = x + 1
            gaps = 0
    tiers = [(first, last) for first, last in bands
             if last - first + 1 <= max(3, round(height * 0.22))]
    return any(
        0 < upper - bottom <= height * 0.45
        and 1 < lower - last <= height * (0.25 if interrupted else 0.6)
        for (upper, last), (lower, _) in zip(tiers, tiers[1:], strict=False)
    )


def note_modifiers(
    note: Box, components: list[Component], digit_height: int,
    gray: Image.Image | None = None, right_limit: int | None = None,
    *, duration_gray: Image.Image | None = None, barlines: tuple[int, ...] = (),
    observe: list[PitchMarkCandidate] | None = None,
    unresolved: list[Box] | None = None,
    digit_boxes: tuple[Box, ...] = (),
    allow_short_joined: bool = False,
    owned_shared_beam: Box | None = None,
) -> tuple[int, int, int, set[Box]]:
    """Return octave, duration slashes/dots and used boxes for a main digit.

    `observe` is the development observation channel of plan §6 step 1: when a list is supplied,
    every pitch-mark candidate this rule rejects is appended with the bucket and the measurements it
    failed. It is None on every production call, changes no decision, and is never read back.
    """
    left, top, right, bottom = note
    center = (left + right) / 2

    def reject(component: Component, stage: MarkRejection, kind: str, **features: object) -> None:
        if observe is None:
            return
        observe.append(PitchMarkCandidate(
            component.box, kind, stage, -1,
            ",".join(f"{key}={value}" for key, value in features.items() if value is not None),
        ))

    def near_note(component: Component) -> bool:
        # Only candidates in this digit's mark neighbourhood are worth reporting: a page-wide dump
        # of every rejected component would measure the page, not the rule.
        return (abs((component.box[0] + component.box[2]) / 2 - center) <= digit_height * 1.2
                and component.box[3] > top - digit_height * 2.5
                and component.box[1] < bottom + digit_height * 2.5)
    line_tiers: list[float] = []
    if observe is not None:
        # Observation only (plan §6 step 4): the height tiers this digit's duration lines live on.
        # Two rounds of gating proved a rejected dot's distance from the digit says nothing about
        # whether it is a mark; the open question is tier semantics — ink lying on a line tier reads
        # as a broken underline fragment, a printed octave dot lives between tiers. Recorded only
        # for the dump, so production behaviour and cost are untouched.
        line_tiers = sorted({
            round(nearby.center_y, 1) for nearby in components
            if nearby.box != note
            and nearby.width >= digit_height * 1.3
            and nearby.height <= max(4, digit_height * 0.17)
            and abs((nearby.box[0] + nearby.box[2]) / 2 - center) <= digit_height * 1.5
            and top - digit_height * 2 <= nearby.center_y <= bottom + digit_height * 2
        })

    def tier_distance(component: Component) -> float:
        # Distance from the candidate's own height to the nearest duration tier, -1 when the digit
        # has no tier near it to compare against.
        return round(min((abs(component.center_y - tier) for tier in line_tiers), default=-1.0), 2)

    dots_above: list[Component] = []
    dots_below: list[Component] = []
    extended_below: list[Component] = []
    duration_dots: list[Component] = []
    lines: list[Component] = []
    joined_lines = 0
    bridged_lines = 0
    clipped_candidates: list[Component] = []
    clipped_duration_total = 0
    joined_local_centers: list[float] = []
    joined_dot_boxes: set[Box] = set()
    used_joined: set[Box] = set()
    bridged: set[Box] = set()
    if gray is not None:
        # A faint two-pixel break near a beam's end can isolate a short fragment
        # that resembles a low octave dot. Corroborate it against the collinear
        # long stroke, using the original pixels and preserving every owned box.
        for line in components:
            if line.box in bridged or not (line.width >= digit_height * 1.3
                    and line.height <= max(4, digit_height * 0.17)):
                continue
            for stub in components:
                if (stub.box == line.box or stub.box in bridged
                        or not 3 <= stub.width <= digit_height * 0.6
                        or stub.height > max(4, digit_height * 0.17)
                        or not 0 <= stub.box[0] - line.box[2] <= digit_height * 0.15
                        or abs(stub.center_y - line.center_y) > digit_height * 0.12):
                    continue
                box = (line.box[0], min(line.box[1], stub.box[1]), stub.box[2],
                       max(line.box[3], stub.box[3]))
                if any(box[0] < bar < box[2] for bar in barlines):
                    continue
                fused = Component(box, line.area + stub.area)
                count, has_dot, local_centers = _joined_underline_and_dot(
                    note, fused, gray, digit_height,
                )
                if count and not has_dot:
                    joined_lines += count
                    bridged_lines += count
                    joined_local_centers.extend(local_centers)
                    bridged.update((line.box, stub.box))
                    used_joined.update((line.box, stub.box))
                    break
    band_components = 0
    dot_reach = digit_height * (0.55 if gray is not None else 0.8)
    # Acceptance stays exactly where it was. `plausible_reach` is only where a rejected dot is still
    # reported as an unresolved mark: measured on this corpus (plan §6 step 4), the printed octave
    # dots the acceptance band misses sit at median 1.29x and at most 1.87x of it, and neither
    # exclusivity nor tier context separates those from dot-shaped ink — so nothing is emitted in
    # that band, and per step 5 the loss is located instead of silent.
    plausible_reach = digit_height * OCTAVE_DOT_REACH
    line_reach = digit_height * (0.55 if gray is not None else 0.72)

    def mark_band(component: Component) -> bool:
        # Rejections are only worth reporting while the component sits in the band a pitch mark can
        # really occupy; lyric rows and system braces would otherwise swamp the dump.
        above, below = top - component.box[3], component.box[1] - bottom
        return (-(digit_height * 0.2) <= above <= dot_reach * 2.5
                or -(digit_height * 0.2) <= below <= dot_reach * 2.5)
    for component in components:
        if component.box == note:
            continue
        if component.box in bridged:
            continue
        c_left, c_top, c_right, c_bottom = component.box
        if (component.box == owned_shared_beam
                and any(c_left < bar < c_right for bar in barlines)):
            continue
        if observe is not None and c_top > bottom and c_top - bottom <= line_reach * 3 \
                and _overlap(left, right, c_left, c_right) > 0:
            band_components += 1
        # Measured on this corpus (plan §6 step 3): 一帘幽梦 prints its octave dots at 0.28-0.33
        # digit heights on an 18px digit, and the 0.32 ceiling rejected 76 of them — 77 missing
        # octaves, two fifths of the campaign's whole octave deficit — by about a tenth of a pixel.
        # Widening it everywhere was gated and cost duration ink instead (dot_extra 2 -> 39,
        # extension_missing 74 -> 110), because one size decision feeds both channels and the octave
        # extractor claims first. So the wider window is positional: only ink lying wholly above or
        # below the digit can be an octave mark at that size. Ink beside the digit at note height is
        # duration ink and keeps the narrow window, so duration keeps ownership of its own dots.
        octave_side = component.box[3] <= top or component.box[1] >= bottom
        # A large side dot needs a compact shape and must lie wholly inside
        # the digit's vertical band, away from the octave and underline zones.
        large_side_dot = (
            top <= c_top < c_bottom <= bottom
            and 0 < c_left - right <= digit_height * 0.8
            and (right_limit is None or c_right < right_limit)
            and max(component.width, component.height)
            <= min(component.width, component.height) * 1.35
        )
        size_limit = digit_height * (
            OCTAVE_DOT_MAX if octave_side else 0.46 if large_side_dot else 0.32
        )
        # A component that only fits because the window was widened also has to be square-ish: an
        # octave mark is round, while the short underline stubs a duration row is built from are two
        # or three times wider than they are tall. Without this the widened window reaches into the
        # duration row and claims its stubs (measured: slash_missing 227 -> 229, plan §6 step 3).
        # Dots inside the narrow window are untouched, so no mark already emitted is lost here.
        wide = octave_side and max(component.width, component.height) > digit_height * 0.32
        square = (component.width <= component.height * 1.7
                  and component.height <= component.width * 1.7)
        size_ok = (3 <= component.width <= size_limit and 3 <= component.height <= size_limit
                   and (not wide or square))
        round_dot = size_ok and component.area >= component.width * component.height * 0.45
        dot_image = gray if gray is not None else duration_gray
        if round_dot and dot_image is not None:
            ink = [(x, y) for x in range(c_left, c_right) for y in range(c_top, c_bottom)
                   if cast(int, dot_image.getpixel((x, y))) < 160]
            if ink:
                xs, ys = zip(*ink, strict=True)
                round_dot = (len(set(xs)) > 1 and len(set(ys)) > 1
                             and abs(correlation(xs, ys)) <= 0.6)
            else:
                round_dot = False
            if not round_dot and size_ok and near_note(component) and mark_band(component):
                reject(component, MarkRejection.INK_CORRELATION, "octave_dot",
                       w=component.width, h=component.height, ink=len(ink))
        if not size_ok and near_note(component) and mark_band(component) and component.area >= 9:
            reject(component, MarkRejection.SIZE_WINDOW, "octave_dot",
                   w=component.width, h=component.height, dh=digit_height,
                   limit=round(digit_height * 0.32, 2))
        elif size_ok and not round_dot and near_note(component) and mark_band(component):
            reject(component, MarkRejection.FILL_RATIO, "octave_dot",
                   w=component.width, h=component.height,
                   fill=round(component.area / max(1, component.width * component.height), 2))
        if round_dot and _inside_fermata_dot(component, components, right - left):
            if near_note(component):
                reject(component, MarkRejection.INSIDE_FERMATA_DOT, "octave_dot",
                       w=component.width, h=component.height)
            continue
        dot = round_dot and (
            abs((c_left + c_right) / 2 - center) <= max(4, (right - left) * 0.23)
        )
        above = dot and 0 < top - c_bottom <= dot_reach
        below = dot and 0 < c_top - bottom <= dot_reach
        if (dot and gray is not None and dot_reach < c_top - bottom <= plausible_reach):
            extended_below.append(component)
        if round_dot and dot and not above and not below and near_note(component) \
                and mark_band(component):
            if unresolved is not None and round_dot and dot and (
                dot_reach < top - c_bottom <= plausible_reach
                or dot_reach < c_top - bottom <= plausible_reach
            ):
                unresolved.append(component.box)
            reject(component, MarkRejection.OUT_OF_REACH, "octave_dot",
                   reach=round(dot_reach, 2), dh=digit_height,
                   above_gap=round(top - c_bottom, 2), below_gap=round(c_top - bottom, 2),
                   note=f"{left},{top},{right},{bottom}",
                   tiers=";".join(str(tier) for tier in line_tiers),
                   tier_dist=tier_distance(component))
        if round_dot and not dot and near_note(component) and mark_band(component):
            reject(component, MarkRejection.HORIZONTAL_OFFSET, "octave_dot",
                   dx=round(abs((c_left + c_right) / 2 - center), 2),
                   limit=round(max(4, (right - left) * 0.23), 2))
        if above:
            dots_above.append(component)
        elif below:
            dots_below.append(component)
        elif (
            round_dot and 0 < c_left - right <= digit_height * 0.8
            and top + (bottom - top) * 0.25 <= component.center_y <= bottom
            and (right_limit is None or c_right < right_limit)
            and not any(
                other.box != component.box
                and 3 <= other.width <= digit_height * 0.32
                and 3 <= other.height <= digit_height * 0.32
                and abs(other.box[0] - c_left) <= digit_height * 0.15
                and digit_height * 0.2 <= abs(other.center_y - component.center_y)
                <= digit_height * 0.9
                for other in components
            )
        ):
            duration_dots.append(component)
        elif (
            (
                0 < c_top - bottom <= line_reach
                or component.box == owned_shared_beam and c_top == bottom
            )
            and component.height <= max(4, digit_height * 0.17)
            and component.width >= max(10, round((right - left) * 0.65))
            and _overlap(left, right, c_left, c_right) >= (right - left) * 0.65
        ):
            joined = (_joined_duration_bands(
                note, component, duration_gray, digit_height, barlines,
            ) if duration_gray is not None else None)
            count = len(joined) if joined is not None else 0
            if joined is not None and count > 1:
                joined_lines += count
                joined_local_centers.extend(
                    (band[0][0] + band[-1][0]) / 2 for band in joined
                )
                used_joined.add(component.box)
            else:
                lines.append(component)
        elif gray is not None:
            count, has_dot, local_centers = _joined_underline_and_dot(
                note, component, gray, digit_height, allow_short=allow_short_joined,
            )
            if count:
                joined_lines += count
                joined_local_centers.extend(local_centers)
                if has_dot:
                    joined_dot_boxes.add(component.box)
                used_joined.add(component.box)
            elif observe is not None and (
                # Duration-band filter: below this digit, roughly on a tier, and overlapping its
                # column. Without it the dump measures the lyric rows and barlines under the staff
                # instead of the underlines — 40,396 of 52,826 first-pass records were `too_thick`
                # text. Mirrors the real condition's neighbourhood, widened by 2.5 on the reach.
                0 < c_top - bottom <= line_reach * 2.5
                and component.height <= digit_height * 0.6
                and _overlap(left, right, c_left, c_right) > 0
            ):
                # Duration ink the rules could not use (plan §8 step 1: attribution before rules).
                # One bucket with every limit beside the measurement it failed, so the dump says
                # which clause dropped the stroke instead of leaving 227 missing underlines a bare
                # counter. Observation only: the branch decision below is unchanged.
                thicknesses = (group_thicknesses(duration_gray, component)
                               if duration_gray is not None else [])
                reject(component, MarkRejection.LINE_NEAR_MISS, "duration_line",
                       below_gap=round(c_top - bottom, 2),
                       reach=round(line_reach, 2),
                       h=component.height, h_limit=round(max(4, digit_height * 0.17), 2),
                       w=component.width,
                       w_limit=round(max(10, round((right - left) * 0.65)), 2),
                       overlap=round(_overlap(left, right, c_left, c_right), 2),
                       overlap_limit=round((right - left) * 0.65, 2),
                       dh=digit_height,
                       # What the fused-tier reading needs before any rule is written
                       # the stroke's own tier structure and whether it reaches into a
                       # neighbour's column. Attempt 1 counted groups blindly and doubled a
                       # pinned fixture: a thick stroke under a digit that already has a tier is
                       # usually another note's beam, so the dump says which of the two it is.
                       span_ratio=round(component.width / max(1, right - left), 2),
                       ext_left=max(0, left - c_left), ext_right=max(0, c_right - right),
                       groups=len(thicknesses),
                       gt=";".join(str(thick) for thick in thicknesses),
                       gt_limit=2,
                       gap=round(component.height - sum(thicknesses), 2),
                       # Ownership facts, per `_digits_covered`: `owner_side` is where the stroke's
                       # centre falls relative to this digit, `covers` counts the digits of the row
                       # its box overlaps, and `fails` lists every clause it failed, not one:
                       # reading of the earlier table had hidden a two-clause population behind a
                       # single label — how candidate #2 came to be built on a misreading.
                       owner_side=("self" if left <= (c_left + c_right) / 2 <= right
                                   else "left" if (c_left + c_right) / 2 < left else "right"),
                       covers=_digits_covered(digit_boxes, component),
                       fails=("F" if top - c_bottom < 0 or c_top - bottom > line_reach else "")
                       + ("T" if component.height > max(4, digit_height * 0.17) else "")
                       + ("N" if component.width < max(10, round((right - left) * 0.65)) else "")
                       + ("O" if _overlap(left, right, c_left, c_right)
                          < (right - left) * 0.65 else ""),
                       digits=len(digit_boxes))
            elif (
                duration_gray is not None
                and c_top <= bottom < c_bottom
                and component.width >= digit_height * 1.3
                and component.height <= digit_height * 0.6
                and c_bottom - bottom <= digit_height * 0.72
                and not any(c_left < bar < c_right for bar in barlines)
                and _overlap(left, right, c_left, c_right) >= (right - left) * 0.65
            ):
                clipped_candidates.append(component)
                used_joined.add(component.box)
        elif duration_gray is not None:
            joined = _joined_duration_bands(
                note, component, duration_gray, digit_height, barlines,
            )
            count = len(joined) if joined is not None else 0
            if joined is not None and count:
                joined_lines += count
                joined_local_centers.extend(
                    (band[0][0] + band[-1][0]) / 2 for band in joined
                )
                used_joined.add(component.box)
    # Above and below marks on one digit are ambiguous; keep them for review.
    if dots_above and dots_below:
        for component in (*dots_above, *dots_below):
            reject(component, MarkRejection.ABOVE_AND_BELOW, "octave_dot",
                   above=len(dots_above), below=len(dots_below))
        dots_above.clear()
        dots_below.clear()
    if len(lines) > 4:
        for component in lines:
            reject(component, MarkRejection.LINE_CAP, "duration_line",
                   count=len(lines), limit=4)
        lines.clear()
    if clipped_candidates and duration_gray is not None:
        clipped_centers = [*joined_local_centers, *(line.center_y for line in lines)]
        clipped_centers = [center for center in clipped_centers
                           if bottom < center <= bottom + round(digit_height * 0.6)]
        clipped_duration_total = _local_duration_tiers(
            note, duration_gray, digit_height, barlines, 4, tuple(clipped_centers),
        )
    if len(duration_dots) > 2:
        for component in duration_dots:
            reject(component, MarkRejection.DURATION_DOT_LIMIT, "duration_dot",
                   count=len(duration_dots))
        duration_dots.clear()
    existing_duration_boxes = [component.box for component in lines]
    existing_duration_boxes.extend(box for box in used_joined)
    faint_bands: list[tuple[int, int, int]] = []
    if gray is not None:
        # A faded beam may have only tiny dark islands, so no long component can
        # seed the continuation rule below. Require dark ink on the same visible band.
        crop_box = (max(0, left - digit_height * 3), min(gray.height, bottom + 1),
                    min(gray.width, right_limit + digit_height if right_limit is not None
                        else right + digit_height * 3),
                    min(gray.height, bottom + round(digit_height * 0.55)))
        for part in connected_components(gray.crop(crop_box), 200):
            # A line continuing beyond this local window can be another voice's
            # slur, rather than a bounded duration beam belonging to this note.
            if part.box[0] == 0 or part.box[2] == crop_box[2] - crop_box[0]:
                continue
            box = (part.box[0] + crop_box[0], part.box[1] + crop_box[1],
                   part.box[2] + crop_box[0], part.box[3] + crop_box[1])
            if any(max(box[1], top) < min(box[3], bottom)
                   for _, top, _, bottom in existing_duration_boxes):
                continue
            dark_columns = sum(any(cast(int, gray.getpixel((x, y))) < 160
                                   for y in range(box[1], box[3]))
                               for x in range(box[0], box[2]))
            if dark_columns < part.width * 0.12:
                continue
            count = _joined_duration_lines(
                note, Component(box, part.area), gray, digit_height, barlines, 200,
            )
            if count:
                faint_bands.append((box[1], box[3], count))
                used_joined.update(component.box for component in components if (
                    box[0] <= component.box[0] and component.box[2] <= box[2]
                    and box[1] <= component.box[1] and component.box[3] <= box[3]
                ))
        for component in components:
            if not (component.width >= max(10, round((right - left) * 0.8))
                    and component.height <= max(4, digit_height * 0.17)
                    and 0 < component.box[1] - bottom <= digit_height * 0.55
                    and (0 < component.box[0] - right <= digit_height * 1.2
                         or 0 < left - component.box[2] <= digit_height * 1.2)):
                continue
            # Recover only a faint continuation of an independently dark beam,
            # never an unsupported grey rule under a quarter note.
            box = (min(left, component.box[0]), component.box[1],
                   max(right, component.box[2]), component.box[3])
            count = _joined_duration_lines(
                note, Component(box, component.area), gray, digit_height, barlines, 210,
            )
            if count:
                used_joined.add(component.box)
                if any(max(top, component.box[1]) < min(bottom, component.box[3])
                       for _, top, _, bottom in existing_duration_boxes):
                    continue
                overlap = next((index for index, (top, bottom, _) in enumerate(faint_bands)
                                if max(top, component.box[1]) < min(bottom, component.box[3])),
                               None)
                if overlap is None:
                    faint_bands.append((component.box[1], component.box[3], count))
                else:
                    band_top, band_bottom, previous_count = faint_bands[overlap]
                    faint_bands[overlap] = (min(band_top, component.box[1]),
                                            max(band_bottom, component.box[3]),
                                            max(previous_count, count))
    # Dark islands in a confirmed faded beam are stroke ink, not octave dots.
    for below_dot in dots_below:
        if below_dot.box in used_joined:
            reject(below_dot, MarkRejection.JOINED_BEAM_OWNED, "octave_dot")
    dots_below = [dot for dot in dots_below if dot.box not in used_joined]
    # Global pixels inside a joined beam's bounds can include an already detached dot.
    # Count that physical mark once, while retaining a second dot outside those bounds.
    joined_dot = any(not any(
        left <= (dot.box[0] + dot.box[2]) / 2 < right
        and top <= dot.center_y < bottom
        for dot in dots_below
    ) for left, top, right, bottom in joined_dot_boxes)
    remaining_joined_lines = joined_lines - bridged_lines
    if remaining_joined_lines > 0 and duration_gray is not None:
        joined_lines = bridged_lines + _local_duration_tiers(
            note, duration_gray, digit_height, barlines, remaining_joined_lines,
            tuple(joined_local_centers),
        )
    base_slashes = len(lines) + joined_lines + sum(count for _, _, count in faint_bands)
    slash_count = max(base_slashes, clipped_duration_total)
    # A single confirmed separator makes a detached mark less ambiguous than stacked tiers.
    if (slash_count == 1 and not dots_above and not dots_below and not joined_dot
            and len(extended_below) == 1):
        candidate = extended_below[0]
        # A dark underline must separate the note from the dot. A nearby text
        # component below the dot is evidence that the dot could be lyric ink.
        if candidate.box not in used_joined and any(
            bottom <= beam.box[1] < beam.box[3] <= candidate.box[1]
            and beam.width >= right - left
            and beam.height <= digit_height * 0.32
            and _overlap(left, right, beam.box[0], beam.box[2]) >= (right - left) * 0.65
            for beam in (*lines, *(part for part in components if part.box in used_joined))
        ) and not any(
            other.height >= digit_height * 0.65
            and 0 <= other.box[1] - candidate.box[3] <= digit_height * 0.25
            and _overlap(candidate.box[0], candidate.box[2], other.box[0], other.box[2]) > 0
            for other in components
        ):
            dots_below.append(candidate)
            if unresolved is not None and candidate.box in unresolved:
                unresolved.remove(candidate.box)
    octave = len(dots_above) - len(dots_below) - int(joined_dot)
    if observe is not None:
        # Emission attribution (plan §11A): what the duration paths concluded for this digit, beside
        # the ink that is actually there. The rejection channel cannot answer where `slash_missing`
        # comes from — two gated candidates over dropped ink moved no byte of any draft — because it
        # measures counts emitted, not ink refused. `raw_tiers` is the decisive field: dark row
        # groups under the digit in the untouched raster, with no components and no rules involved.
        # Where
        # `raw_tiers` exceeds `slash`, tiers are being lost after the ink exists (a counting path);
        # where `raw_tiers` is 0 and `slash` is too, the ink never became a component at all and no
        # constant in this file can help.
        raw = (len(group_thicknesses(
            duration_gray,
            Component((left, bottom + 1, right, bottom + max(4, round(digit_height * 0.6))), 0),
        )) if duration_gray is not None else -1)
        observe.append(PitchMarkCandidate(
            note, "duration_emit", MarkRejection.EMISSION, -1,
            f"lines={len(lines)},joined={joined_lines},bridged={bridged_lines},"
            f"faint={sum(count for _, _, count in faint_bands)},"
            f"clipped={clipped_duration_total},base={base_slashes},slash={slash_count},"
            f"dots={len(duration_dots)},band={band_components},raw_tiers={raw},"
            f"dh={digit_height},width={right - left}",
        ))
    used = {
        component.box for component in (*dots_above, *dots_below, *duration_dots, *lines)
    }
    used.update(used_joined)
    return (octave, slash_count, len(duration_dots), used)

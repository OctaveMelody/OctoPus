"""Place printed lyric words under their visible music row."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from statistics import linear_regression, median

from .components import Box
from .decorations import score_text_kind
from .observations import MusicRow, PageObservation
from .text import MIN_TEXT_SPAN_CONFIDENCE, TextSpan

_DYNAMICS = {
    "ppp", "pp", "p", "mp", "mf", "f", "ff", "fff", "rit", "dim", "cresc",
    "d.s", "d.c", "d.s. fine", "d.c. fine",
}
_CJK_CHARACTERS = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
SCORE_NAVIGATION_TEXT = re.compile(
    r"(?<![A-Za-z])D\s*[.．]?\s*[SC]\s*[.．]?(?![A-Za-z])", re.IGNORECASE,
)
_PERFORMER = re.compile(r"[（(]\s*([女男合](?:\s*声)?)\s*[）)]")
_ANNOTATION = re.compile(r"[（(]\s*[女男合](?:\s*声)?\s*[）)]|[①-⑳]|(?<!\d)\d+[.．](?!\d)")
_ROMAN_VERSE = re.compile(
    r"(?<!\S)(?:I{2,3}|IV|VI{1,3}|IX|XI{1,3})[.．](?=\s*[\u3400-\u9fff])",
)
_CHORD = re.compile(r"[A-G][#♯b♭]?(?:maj|min|dim|aug|sus|add|m)?\d*")
_PAGINATION = re.compile(
    r"(?:第\s*\d+\s*页\s*)?共\s*\d+\s*页|第\s*\d+\s*页|page\s+\d+(?:\s+of\s+\d+)?",
    re.I,
)
_MIN_BASELINE_TOLERANCE = 9
_LYRIC_PUNCTUATION = frozenset("，。！？、,.!?；;：:")
_PERFORMER_LIST = re.compile(r"[\u3400-\u9fff]{2,4}(?:、[\u3400-\u9fff]{2,4}){2,}演唱")


@dataclass(frozen=True, slots=True)
class LyricDraft:
    body: str
    regions: tuple[Box, ...]
    slot_constrained: bool = False
    accepted_slot_groups: tuple[tuple[str, ...] | None, ...] = ()


def _is_lyric_text(value: str) -> bool:
    text = value.strip()
    return score_text_kind(text) is None and text.lower().rstrip(".．") not in _DYNAMICS and (
        any("\u3400" <= character <= "\u9fff" for character in text)
        or _ANNOTATION.fullmatch(text) is not None
        or any(character.isalpha() for character in text)
    )


def _is_lyric_punctuation(value: str) -> bool:
    text = value.strip()
    return bool(text) and all(character in _LYRIC_PUNCTUATION for character in text)


def _lyric_units(span: TextSpan) -> list[tuple[str, float]]:
    source_text = span.text.strip()
    text = source_text
    if not text:
        return []
    direction = SCORE_NAVIGATION_TEXT.search(text)
    if (direction is not None and not text[direction.end():].strip()
            and _CJK_CHARACTERS.search(text[:direction.start()])):
        # Keep the lyrics before an unresolved score direction. The original span remains
        # available to the ownership review, and its full width still locates the lyric glyphs.
        text = text[:direction.start()].rstrip()
    if any("\u3400" <= character <= "\u9fff" for character in text) or _ANNOTATION.fullmatch(text):
        units: list[tuple[str, float]] = []
        width = span.box[2] - span.box[0]
        # Fused verse numbers share one untimed label. Match against the
        # original string so following syllables retain their OCR positions.
        labels = re.match(r"^(?:[1-9][.．]\s*){2,}(?=[\u3400-\u9fff])", text)
        start = 0
        if labels:
            label_text = " ".join(re.findall(r"[1-9][.．]", labels.group()))
            units.append((f'"{label_text}"', span.box[0]))
            start = labels.end()
        pattern = re.compile(_ANNOTATION.pattern + "|" + _ROMAN_VERSE.pattern + "|.")
        for match in pattern.finditer(text, start):
            word = match.group()
            if word.isspace():
                continue
            label = _PERFORMER.fullmatch(word)
            x = (
                sum(span.character_centers[match.start():match.end()]) / len(word)
                if len(span.character_centers) == len(source_text)
                else span.box[0] + width * (match.start() + len(word) / 2) / len(source_text)
            )
            if label:
                performer = "".join(label.group(1).split())
                units.append((f'"({performer})"', x))
            elif _ANNOTATION.fullmatch(word) or _ROMAN_VERSE.match(text, match.start()):
                units.append((f'"{word}"', x))
            elif word in "，。！？、,.!?；;：:" and units:
                previous, position = units[-1]
                units[-1] = (previous + word, position)
            else:
                units.append((word, x))
        return units
    width = span.box[2] - span.box[0]
    units = []
    aligned_boxes = (len(span.character_boxes) == len(text)
                     and len(span.character_centers) == len(text) and span.height > 0)
    for match in re.finditer(_ANNOTATION.pattern + r"|\S+", text):
        annotation = _ANNOTATION.fullmatch(match.group()) is not None
        boundaries = [match.start()]
        if aligned_boxes and not annotation:
            for index in range(match.start() + 1, match.end()):
                previous, following = text[index - 1], text[index]
                if not (following.isascii() and following.isalpha()
                        and (previous.isalpha() or previous in ",.;:!?-")):
                    continue
                if (previous in ",.;:!?-"
                        and (index < match.start() + 2 or not text[index - 2].isalpha())):
                    continue
                gap = span.character_boxes[index][0] - span.character_boxes[index - 1][2]
                # A printed blank separates words; a trailing syllable hyphen corroborates less.
                if gap >= span.height * (0.5 if previous == "-" else 1.0):
                    boundaries.append(index)
        boundaries.append(match.end())
        for start, end in zip(boundaries, boundaries[1:], strict=False):
            word = text[start:end]
            # A recovered word starts at its leading glyph; its mean can cross a melisma.
            if len(boundaries) > 2:
                x = span.character_centers[start]
            elif len(span.character_centers) == len(text):
                x = sum(span.character_centers[start:end]) / len(word)
            else:
                x = span.box[0] + width * (start + len(word) / 2) / len(text)
            units.append((f'"{word}"' if annotation else word, x))
    return units


def _deduplicate_overlapping_glyphs(spans: list[TextSpan]) -> tuple[TextSpan, ...]:
    """Keep the clearer reading of the same ink across lyric baselines."""
    selected: list[TextSpan | None] = [None] * len(spans)
    occupied: list[tuple[Box, int, TextSpan, str]] = []
    shared = [(span.text, span.box) for span in spans
              if span.lyric_baselines and len(span.text) == 1]
    ambiguous = _multibaseline_glyphs(spans)
    order = sorted(range(len(spans)), key=lambda index: (
        -spans[index].confidence, spans[index].box, spans[index].text, index,
    ))
    for span_index in order:
        span = spans[span_index]
        boxes = span.character_boxes
        if len(boxes) != len(span.text):
            selected[span_index] = span
            continue

        kept: list[int] = []
        for index, box in enumerate(boxes):
            left, top, right, bottom = box
            if right <= left or bottom <= top:
                kept.append(index)
                continue
            if (span_index, index) in ambiguous:
                continue
            # A brace owns this glyph on both baselines. Remove any duplicate OCR reading.
            if not span.lyric_baselines and any(
                span.text[index] == character and _glyph_boxes_overlap(box, shared_box)
                for character, shared_box in shared
            ):
                continue
            center_y = (top + bottom) / 2
            duplicate = any(
                abs(center_y - (other_box[1] + other_box[3]) / 2) <= max(
                    9, min(bottom - top, other_box[3] - other_box[1]) * 0.42,
                )
                and _overlapping_readings_share_ink(
                    span.text[index], other_character, box, other_box,
                )
                for other_box, other_index, other, other_character in occupied
                if other_index != span_index
            )
            if not duplicate:
                kept.append(index)
                occupied.append((box, span_index, span, span.text[index]))

        while kept and span.text[kept[0]].isspace():
            kept.pop(0)
        while kept and span.text[kept[-1]].isspace():
            kept.pop()
        if not kept:
            continue
        if kept == list(range(len(span.text))):
            selected[span_index] = span
            continue

        character_boxes = tuple(boxes[index] for index in kept)
        centers = (
            tuple(span.character_centers[index] for index in kept)
            if len(span.character_centers) == len(span.text)
            else tuple((box[0] + box[2]) / 2 for box in character_boxes)
        )
        selected[span_index] = replace(
            span,
            text="".join(span.text[index] for index in kept),
            box=(min(box[0] for box in character_boxes),
                 min(box[1] for box in character_boxes),
                 max(box[2] for box in character_boxes),
                 max(box[3] for box in character_boxes)),
            character_centers=centers,
            character_boxes=character_boxes,
        )
    def already_positioned(span: TextSpan) -> bool:
        # Whole-page OCR sometimes provides just the outer box for a single
        # glyph. Only suppress it if a retained crop covers that same ink.
        # A braced syllable belongs to multiple verses and must survive.
        if (span.character_boxes or span.lyric_baselines
                or not _CJK_CHARACTERS.fullmatch(span.text)):
            return False
        return any(
            other_character == span.text and len(other.text) > 1 and other.confidence >= 0.9
            and abs(span.center_x - (box[0] + box[2]) / 2) <= span.height * 0.3
            and abs(span.center_y - (box[1] + box[3]) / 2) <= span.height * 0.3
            and _glyph_boxes_overlap(box, span.box)
            for box, _, other, other_character in occupied
        )

    return tuple(span for span in selected if span is not None and not already_positioned(span))


def _multibaseline_glyphs(spans: list[TextSpan]) -> set[tuple[int, int]]:
    """Find tall OCR boxes that cover glyphs on two separate lyric baselines."""
    glyphs = tuple(
        (span_index, index, box)
        for span_index, span in enumerate(spans)
        if len(span.character_boxes) == len(span.text)
        for index, box in enumerate(span.character_boxes)
        if box[2] > box[0] and box[3] > box[1]
    )
    ambiguous: set[tuple[int, int]] = set()
    for span_index, character_index, box in glyphs:
        box_height = box[3] - box[1]
        overlapping = tuple(
            (other_span_index, other_index, other_box)
            for other_span_index, other_index, other_box in glyphs
            if other_span_index != span_index and _glyph_boxes_overlap(box, other_box)
        )
        for position, (first_span, _, first_box) in enumerate(overlapping):
            first_center = (first_box[1] + first_box[3]) / 2
            first_height = first_box[3] - first_box[1]
            for second_span, _, second_box in overlapping[position + 1:]:
                if first_span == second_span:
                    continue
                second_center = (second_box[1] + second_box[3]) / 2
                second_height = second_box[3] - second_box[1]
                baseline_tolerance = max(9, min(first_height, second_height) * 0.42)
                if (abs(first_center - second_center) <= baseline_tolerance
                        or box_height < max(first_height, second_height) * 1.5
                        or box[1] > min(first_center, second_center)
                        or box[3] < max(first_center, second_center)):
                    continue
                ambiguous.add((span_index, character_index))
                break
            if (span_index, character_index) in ambiguous:
                break
    return ambiguous


def _glyph_boxes_overlap(first: Box, second: Box) -> bool:
    first_width = first[2] - first[0]
    second_width = second[2] - second[0]
    first_height = first[3] - first[1]
    second_height = second[3] - second[1]
    if min(first_width, second_width, first_height, second_height) <= 0:
        return False
    overlap_x = max(0, min(first[2], second[2]) - max(first[0], second[0]))
    overlap_y = max(0, min(first[3], second[3]) - max(first[1], second[1]))
    return (overlap_x * 2 >= min(first_width, second_width)
            and overlap_y * 2 >= min(first_height, second_height))


def _overlapping_readings_share_ink(
    first_character: str, second_character: str, first: Box, second: Box,
) -> bool:
    """Distinguish duplicate glyphs from different characters in a merged tall box."""
    if not _glyph_boxes_overlap(first, second):
        return False
    if first_character == second_character:
        return True

    overlap_width = max(0, min(first[2], second[2]) - max(first[0], second[0]))
    overlap_height = max(0, min(first[3], second[3]) - max(first[1], second[1]))
    overlap_area = overlap_width * overlap_height
    larger_area = max(
        (first[2] - first[0]) * (first[3] - first[1]),
        (second[2] - second[0]) * (second[3] - second[1]),
    )
    # Conflicting OCR readings can represent one glyph when their boxes are nearly
    # coextensive. A tall box spanning adjacent lyric rows is not that evidence.
    return overlap_area * 2 >= larger_area


def _assemble(spans: list[TextSpan], notes: MusicRow) -> str:
    return _assemble_with_slots(spans, notes)[0]


def _latin_syllable(word: str) -> bool:
    """Whether a syllable takes part in slot separators: printed Latin text, not CJK."""
    return bool(word) and any(character.isalpha() for character in word) \
        and not _CJK_CHARACTERS.search(word)


def _empty_run(slots: list[list[str] | None], index: int) -> int:
    """How many consecutive empty slots start at this position."""
    run = 0
    while index + run < len(slots) and slots[index + run] is None:
        run += 1
    return run


def _assemble_with_slots(
    spans: list[TextSpan], notes: MusicRow,
) -> tuple[str, tuple[tuple[str, ...] | None, ...], bool]:
    centers = [(note.box[0] + note.box[2]) / 2 for note in notes.notes]
    if not centers:
        return "", (), False
    assigned: dict[int, list[str]] = {}
    units = [
        unit for span in sorted(spans, key=lambda item: item.box[0])
        for unit in _lyric_units(span)
    ]
    # OCR without character boxes estimates evenly spaced character centers. When
    # this creates an adjacent collision and an empty note in a closed measure,
    # the measure's one-syllable-per-note slot count is a conservative prior.
    # Exact character evidence, rests, genuine extra syllables and large movement
    # remain on the ordinary nearest-column path (including legitimate ~ joins).
    constrained = _measure_slot_priors(spans, units, notes, centers)
    for position, (word, x) in enumerate(units):
        target_position = position
        if word.startswith('"'):
            target_position, x = next(
                ((later_position, later_x)
                 for later_position, (later_word, later_x) in enumerate(
                     units[position + 1:], start=position + 1,
                 ) if not later_word.startswith('"')), (position, x),
            )
        index = constrained.get(target_position, min(
            range(len(centers)), key=lambda position: abs(centers[position] - x),
        ))
        assigned.setdefault(index, []).append(word)
    accepted = tuple(
        tuple(words) if (words := assigned.get(index)) is not None else None
        for index in range(len(centers))
    )
    if not assigned:
        return "", accepted, bool(constrained)
    body = []
    previous_words: list[str] | None = None
    # A single empty slot inside running Latin text is a slot of its own, so the separators around
    # it stay (`now/@/I'm`); a run of two or more attaches to the syllable that follows
    # (`lieved@@Through`). Measured on the adjudicated corpus: 15 of 19 gold empty slots in a row
    # that uses separators are single and separator-flanked, and every gold run of two is attached.
    slots: list[list[str] | None] = [
        assigned.get(index) for index in range(max(assigned) + 1)
    ]
    separated_empty_slot = False
    for index, words in enumerate(slots):
        if words is None:
            lone = (previous_words is not None and len(previous_words) > 0
                    and _latin_syllable(previous_words[-1])
                    and _empty_run(slots, index) == 1)
            body.append("/@" if lone else "@")
            previous_words = None
            separated_empty_slot = lone
            continue
        lyric_words = [word for word in words if not word.startswith('"')]
        if (lyric_words and _latin_syllable(lyric_words[0])
                and (separated_empty_slot
                     or (previous_words and _latin_syllable(previous_words[-1])))):
            body.append("/")
        separated_empty_slot = False
        body.append("".join(
            ("~" if position and not word.startswith('"')
             and not words[position - 1].startswith('"') else "") + word
            for position, word in enumerate(words)
        ))
        previous_words = lyric_words
    return "".join(body), accepted, bool(constrained)


def _measure_slot_priors(
    spans: list[TextSpan], units: list[tuple[str, float]], row: MusicRow, centers: list[float],
) -> dict[int, int]:
    """Repair only bounded adjacent collisions with a corroborated syllable count."""
    if any(span.character_centers for span in spans) or any(
        span.confidence < 0.9 for span in spans
    ):
        return {}
    result: dict[int, int] = {}
    bars = sorted(set(row.barlines))
    for left, right in zip(bars, bars[1:], strict=False):
        slots = [index for index, x in enumerate(centers) if left < x < right]
        words = [index for index, (word, x) in enumerate(units)
                 if left < x < right and not word.startswith('"')]
        if len(slots) < 2 or len(slots) != len(words) or any(
            row.notes[index].digit == "0" for index in slots
        ):
            continue
        # The prior is for single Chinese syllables, with attached punctuation.
        # Latin words have no reliable syllable count without linguistic analysis.
        if any(not re.fullmatch(r"[\u3400-\u9fff][，。！？、,.!?；;：:]*", units[index][0])
               for index in words):
            continue
        nearest = [min(slots, key=lambda slot: abs(centers[slot] - units[index][1]))
                   for index in words]
        if len(set(nearest)) == len(slots):
            continue
        if any(
            abs(centers[slot] - units[word][1]) >
            (row.notes[slot].box[3] - row.notes[slot].box[1]) * 0.75
            or abs(nearest[index] - slot) > 1
            or abs(centers[nearest[index]] - centers[slot]) >
            (row.notes[slot].box[3] - row.notes[slot].box[1]) * 1.5
            for index, (word, slot) in enumerate(zip(words, slots, strict=True))
        ):
            continue
        result.update(zip(words, slots, strict=True))
    return result


@dataclass(frozen=True, slots=True)
class LyricSpanRejection:
    """One text span seen near one music row, and every reason it is not a lyric of that row.

    The filter used to be a single `or` chain, so nothing could say *why* a printed syllable was
    not taken - and "why" is what the P0-2 attribution needs (plan §7.0c): 27 missing syllables are
    spans OCR returned and reported as unowned, so a clause here refused them. Letters, not numbers,
    read without re-deriving constants: C confidence, H height, B band position, T text role,
    M music-adjacent ink, D DSB branch, P pagination, R page corner. Empty means the span was taken.
    """

    box: Box
    text: str
    row_index: int
    fails: str
    features: str


def _span_refusals(
    span: TextSpan, *, digit_height: int, top: float, bottom: float,
    branch_boxes: tuple[Box, ...], page: PageObservation, next_index: int,
) -> str:
    """Every reason this span is not a lyric of this row, as letters ("" means it is one).

    Mirrors the filter in `extract_lyrics` exactly; the filter asks this function instead of holding
    the same conditions twice, so a record can never describe a rule the code does not apply.
    """
    tall_enough = (span.height >= digit_height * 0.58
                   or span.text == "一" and span.confidence >= 0.95
                   or _is_lyric_punctuation(span.text))
    return (
        ("C" if span.confidence < MIN_TEXT_SPAN_CONFIDENCE else "")
        + ("" if tall_enough else "H")
        + ("" if top <= span.center_y < bottom else "B")
        + ("" if _is_lyric_text(span.text) or _is_lyric_punctuation(span.text) else "T")
        + ("M" if span.box in page.non_lyric_regions else "")
        + ("D" if any(left <= span.center_x <= right and upper <= span.center_y <= lower
                      for left, upper, right, lower in branch_boxes) else "")
        + ("P" if next_index == len(page.rows) and span.box[3] >= page.height - digit_height
                    and _PAGINATION.fullmatch(span.text.strip()) else "")
        + ("R" if span.box[0] > page.width * 0.6 and span.box[2] > page.width * 0.9
                    and span.box[3] > page.height - digit_height else "")
    )


def _chord_band_for_next_row(band: list[TextSpan], following: MusicRow) -> bool:
    """Keep a line of chord symbols immediately above its next music row out of lyrics."""
    values = [span.text.strip() for span in band]
    if (len(values) < 3 or len(set(values)) < 2 or not any(len(value) > 1 for value in values)
            or not all(_CHORD.fullmatch(value) for value in values) or not following.notes):
        return False
    height = median(note.box[3] - note.box[1] for note in following.notes)
    gap = following.box[1] - max(span.box[3] for span in band)
    centers = [(note.box[0] + note.box[2]) / 2 for note in following.notes]
    aligned = sum(min(abs(span.center_x - x) for x in centers) <= height for span in band)
    return 0 <= gap <= height and aligned * 4 >= len(band) * 3


def _overfull_lyric_band(band: list[TextSpan], row: MusicRow, height: int) -> bool:
    """Keep aligned word lyrics when a few note glyphs were not recognized."""
    units = [(word, x) for span in band for word, x in _lyric_units(span)
             if not word.startswith('"')]
    if (len(band) < 4 or len(row.notes) < 4 or len(units) > len(row.notes) * 1.25
            or any(_CJK_CHARACTERS.search(word) for word, _ in units)):
        return False
    centers = [(note.box[0] + note.box[2]) / 2 for note in row.notes]
    matched = []
    for _, x in units:
        index = min(range(len(centers)), key=lambda i: abs(centers[i] - x))
        if abs(centers[index] - x) <= height:
            matched.append(index)
    return len(matched) * 4 >= len(units) * 3 and len(set(matched)) * 5 >= len(centers) * 3


def _is_credit_footer(
    band: list[TextSpan], previous: list[TextSpan], page: PageObservation, height: int,
) -> bool:
    """Separate printed credits below the final sung line."""
    if len(band) != 1 or not previous:
        return False
    span = band[0]
    width = span.box[2] - span.box[0]
    previous_width = max(item.box[2] for item in previous) - min(item.box[0] for item in previous)
    if (_PERFORMER_LIST.fullmatch(span.text.strip())
            and span.center_y - max(item.center_y for item in previous) >= height
            and width <= previous_width * 0.6):
        return True
    if span.box[1] - max(item.box[3] for item in previous) < height * 0.5:
        return False
    letters = len(_CJK_CHARACTERS.findall(span.text))
    previous_letters = sum(len(_CJK_CHARACTERS.findall(item.text)) for item in previous)
    if letters < 6 or not previous_letters:
        return False
    if width / letters > 0.75 * previous_width / previous_letters:
        return False
    return any(
        dash.text.strip() in {"——", "━━", "──"}
        and span.box[0] + height <= dash.box[0] < dash.box[2] <= span.box[2] - height
        and abs(dash.center_y - span.center_y) <= height * 0.25
        for dash in page.text_spans
    )


def _numbered_verse_continuation(bands: list[list[TextSpan]], height: int) -> None:
    """Separate a merged continuation when later numbered verses establish its owner."""
    labels = []
    for band_index, band in enumerate(bands):
        for span in band:
            for match in re.finditer(r"(?<!\d)(\d+)[.．](?!\d)", span.text):
                if not _CJK_CHARACTERS.search(span.text[match.end():]):
                    continue
                if len(span.character_centers) != len(span.text):
                    return
                labels.append((int(match.group(1)), band_index, span, match.start()))
    if len(labels) != 3:
        return
    (number, index, span, start), second, third = labels
    target = 2 * second[1] - third[1]
    if (second[0] != number + 1 or third[0] != number + 2
            or third[1] - second[1] != 2 or target < 0 or index != target + 1
            or not start or not span.text[:start].rstrip().endswith(('。', '！', '？', '!', '?'))
            or not _CJK_CHARACTERS.search(span.text[start:])
            or not bands[target] or not all(item.character_centers for item in bands[target])):
        return
    label_x = span.character_centers[start]
    if (any(abs(item[2].character_centers[item[3]] - label_x) > height for item in labels[1:])
            or max(item.character_centers[-1] for item in bands[target]) >= label_x - height
            or span.character_centers[start - 1] >= label_x - height):
        return
    boxes = span.character_boxes if len(span.character_boxes) == len(span.text) else ()
    before = replace(span, text=span.text[:start], character_centers=span.character_centers[:start],
                     character_boxes=boxes[:start])
    after = replace(span, text=span.text[start:], character_centers=span.character_centers[start:],
                    character_boxes=boxes[start:])
    bands[index].remove(span)
    bands[index].append(before)
    bands[target].append(after)


def extract_lyrics(
    page: PageObservation, row_index: int, band_after_index: int | None = None,
    observe: list[LyricSpanRejection] | None = None,
) -> tuple[LyricDraft, ...]:
    row = page.rows[row_index]
    after_index = band_after_index if band_after_index is not None else row_index
    after = page.rows[after_index]
    digit_height = max(16, round(sum(note.box[3] - note.box[1] for note in row.notes) /
                                 len(row.notes)))
    next_index = max(row_index, after_index) + 1
    continuation = next((overlay for overlay in page.dsb_overlays
                         if overlay.anchor == row_index and overlay.continuation), None)
    alignment_row = row
    overlay = next((overlay for overlay in page.dsb_overlays
                    if overlay.anchor == row_index), None)
    if overlay is not None:
        # The emitted JPS lyric stream includes the lower DSB branch, even when
        # the observed anchor row starts after a closing brace. Keep its note
        # slots so later syllables receive the necessary skips; upper notes are
        # a parallel stream, and sustain dashes do not consume lyric slots.
        lower = page.rows[overlay.lower]
        main_notes = tuple(note for note in row.notes if not (
            overlay.standalone or overlay.closing_x is not None
            and overlay.box[0] <= note.box[0] <= overlay.closing_x
        ))
        main_bars = tuple(x for x in row.barlines if not (
            overlay.standalone or overlay.closing_x is not None
            and overlay.box[0] <= x <= overlay.closing_x
        ))
        alignment_row = replace(
            row, notes=tuple(sorted((*main_notes, *lower.notes), key=lambda note: note.box[0])),
            barlines=tuple(sorted(set((*main_bars, *lower.barlines)))),
        )
    branch_boxes = tuple(
        page.rows[index].box for index in (continuation.upper, continuation.lower)
    ) if continuation else ()
    if continuation and next_index in {continuation.upper, continuation.lower}:
        next_index = max(continuation.upper, continuation.lower) + 1
    next_top = page.rows[next_index].box[1] if next_index < len(page.rows) else page.height
    top = after.box[3] + max(7, digit_height * 0.18)
    ordinary_bottom = min(next_top - 7, after.box[3] + digit_height * 4.6)
    bottom = next_top - 7
    xs = [(note.box[0] + note.box[2]) / 2 for note in after.notes]
    ys = [(note.box[1] + note.box[3]) / 2 for note in after.notes]
    slope = linear_regression(xs, ys).slope if len(set(xs)) > 1 else 0
    # Smaller drift already fits one lyric band and can reflect unequal numeral ink heights.
    if abs(slope) * (max(xs) - min(xs)) <= _MIN_BASELINE_TOLERANCE:
        slope = 0

    def baseline(span: TextSpan) -> float:
        return span.center_y - slope * span.center_x

    lyric_spans = []
    punctuation_spans = []
    for span in page.text_spans:
        refusals = _span_refusals(span, digit_height=digit_height, top=top, bottom=bottom,
                                  branch_boxes=branch_boxes, page=page, next_index=next_index)
        if observe is not None and after.box[3] - digit_height <= span.center_y < next_top:
            # Only spans in this row's lyric corridor: a page of rows would otherwise multiply every
            # span by the row count. The corridor runs from one digit height above the row to the
            # next row's top - deliberately wider than the band, because a printed syllable just
            # outside the band is exactly the case that needs a number on it.
            observe.append(LyricSpanRejection(
                span.box, span.text, row_index, refusals,
                f"conf={span.confidence:.2f},h={span.height},dh={digit_height},"
                f"band=({top},{bottom}),dy={round(span.center_y - top)},"
                f"next_top={next_top},ordinary_bottom={round(ordinary_bottom)}",
            ))
        if refusals:
            continue
        if _is_lyric_punctuation(span.text):
            punctuation_spans.append(span)
        else:
            lyric_spans.append(span)

    # A cropped reading can leave a source-supported comma as its own span.
    # Attach it only to a preceding lyric glyph on the same baseline and nearby.
    for punctuation in sorted(punctuation_spans, key=lambda span: span.box[0]):
        punctuation_start = len(punctuation.text) - len(punctuation.text.lstrip())
        punctuation_end = len(punctuation.text.rstrip())
        punctuation_text = punctuation.text[punctuation_start:punctuation_end]
        punctuation_centers = (
            punctuation.character_centers[punctuation_start:punctuation_end]
            if len(punctuation.character_centers) == len(punctuation.text)
            else tuple(punctuation.center_x for _ in punctuation_text)
        )
        punctuation_boxes = (
            punctuation.character_boxes[punctuation_start:punctuation_end]
            if len(punctuation.character_boxes) == len(punctuation.text) else ()
        )
        owners = []
        for index, span in enumerate(lyric_spans):
            if abs(baseline(span) - baseline(punctuation)) > max(
                _MIN_BASELINE_TOLERANCE,
                min(span.height, punctuation.height) * 0.42,
            ):
                continue
            end_center = (
                span.character_centers[-1]
                if len(span.character_centers) == len(span.text) else span.box[2]
            )
            center_gap = punctuation_centers[0] - end_center
            position_tolerance = max(8.0, min(span.height, punctuation.height) * 0.75)
            box_gap = max(
                span.box[0] - punctuation.box[2],
                punctuation.box[0] - span.box[2], 0,
            )
            box_tolerance = max(4.0, min(span.height, punctuation.height) * 0.25)
            if (-position_tolerance * 0.25 <= center_gap <= position_tolerance
                    and box_gap <= box_tolerance):
                owners.append((abs(center_gap), -span.confidence, index))
        if not owners:
            continue
        _, _, owner_index = min(owners)
        owner = lyric_spans[owner_index]
        duplicate_count = 0
        for count in range(min(len(owner.text), len(punctuation_text)), 0, -1):
            if owner.text[-count:] != punctuation_text[:count]:
                continue
            if len(owner.character_boxes) == len(owner.text) and len(punctuation_boxes) == len(
                punctuation_text
            ):
                duplicate = all(
                    _glyph_boxes_overlap(first, second)
                    for first, second in zip(
                        owner.character_boxes[-count:], punctuation_boxes[:count], strict=True,
                    )
                )
            elif (len(owner.character_centers) == len(owner.text)
                  and len(punctuation_centers) == len(punctuation_text)):
                tolerance = max(2.0, min(owner.height, punctuation.height) * 0.2)
                duplicate = all(
                    abs(first - second) <= tolerance
                    for first, second in zip(
                        owner.character_centers[-count:], punctuation_centers[:count],
                        strict=True,
                    )
                )
            else:
                duplicate = False
            if duplicate:
                duplicate_count = count
                break
        punctuation_text = punctuation_text[duplicate_count:]
        punctuation_centers = punctuation_centers[duplicate_count:]
        punctuation_boxes = punctuation_boxes[duplicate_count:]
        if not punctuation_text:
            continue
        punctuation_box = punctuation.box
        if duplicate_count and punctuation_boxes:
            punctuation_box = (
                min(box[0] for box in punctuation_boxes), min(box[1] for box in punctuation_boxes),
                max(box[2] for box in punctuation_boxes), max(box[3] for box in punctuation_boxes),
            )
        centers = (
            (*owner.character_centers, *punctuation_centers)
            if len(owner.character_centers) == len(owner.text) else ()
        )
        boxes = (
            (*owner.character_boxes, *punctuation_boxes)
            if (len(owner.character_boxes) == len(owner.text)
                and len(punctuation_boxes) == len(punctuation_text))
            else ()
        )
        lyric_spans[owner_index] = TextSpan(
            owner.text + punctuation_text,
            (min(owner.box[0], punctuation_box[0]), min(owner.box[1], punctuation_box[1]),
             max(owner.box[2], punctuation_box[2]), max(owner.box[3], punctuation_box[3])),
            min(owner.confidence, punctuation.confidence), centers, owner.lyric_baselines, boxes,
        )
    # A right-aligned footer touching the page edge is outside the lyric band.
    # Resolve duplicates across the complete lyric region before dividing it into
    # baselines. A tall page-OCR box can sit between two rows and otherwise be
    # grouped with just one row, stealing a distinct glyph from that reading.
    spans = list(_deduplicate_overlapping_glyphs(lyric_spans))
    bands: list[list[TextSpan]] = []
    for span in sorted((span for span in spans if not span.lyric_baselines),
                       key=baseline):
        if bands and abs(baseline(span) - baseline(bands[-1][0])) <= max(
            _MIN_BASELINE_TOLERANCE, min(span.height, bands[-1][0].height) * 0.42
        ):
            bands[-1].append(span)
        else:
            bands.append([span])
    _numbered_verse_continuation(bands, digit_height)
    drafts = []
    previous_band: list[TextSpan] = []
    for band in bands:
        if next_index < len(page.rows) and _chord_band_for_next_row(band, page.rows[next_index]):
            continue
        syllables = [word for span in band for word, _ in _lyric_units(span)
                     if not word.startswith('"')]
        # A line with more sung units than available note slots is likely prose,
        # a credit, or an OCR merge; leave it for text-ownership review.
        if not syllables or (len(syllables) > len(alignment_row.notes)
                             and not _overfull_lyric_band(band, alignment_row, digit_height)):
            continue
        # Additional verses need a continuous lyric baseline, bounded by the next music row.
        if min(span.center_y for span in band) >= ordinary_bottom:
            if (not previous_band
                    or baseline(band[0]) - baseline(previous_band[0])
                    > min(median(span.height for span in band),
                          median(span.height for span in previous_band)) * 1.5):
                continue
        if (row_index == len(page.rows) - 1
                and _is_credit_footer(band, previous_band, page, digit_height)):
            continue
        previous_band = list(band)
        band.extend(span for span in spans if any(
            abs(baseline - band[0].center_y) <= digit_height * 0.5
            for baseline in span.lyric_baselines
        ))
        body, accepted_slot_groups, constrained = _assemble_with_slots(band, alignment_row)
        if body:
            drafts.append(LyricDraft(
                body, tuple(span.box for span in band), constrained, accepted_slot_groups,
            ))
    return tuple(drafts)

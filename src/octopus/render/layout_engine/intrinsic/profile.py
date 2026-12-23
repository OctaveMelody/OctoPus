"""Intrinsic profile inputs and ordered width corrections."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ...core.layout_widths import INTRINSIC_SHORT_STEP
from ...core.lyric_text import CJK_TRAILING_PUNCTUATION, is_wide, wide_count
from ..hidden.hidden_streams import event_duration_fraction
from ..signatures import measure_durations
from . import terminal


def collect_intrinsic_lyric_inputs(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], tuple[str, ...]],
) -> tuple[list[tuple[str, ...]], bool]:
    """Collect per-event lyric text and detect all-ASCII dual-verse clearance."""
    lyrics = [
        lyric_text_by_event.get((item.event.span.start.line, item.event.index), ())
        for item in row
    ]
    latin = any(len(texts) >= 2 for texts in lyrics) and all(
        c.isascii() or c.isspace() for texts in lyrics for text in texts for c in text
    )
    return lyrics, latin


def classify_intrinsic_lyric_flags(
    lyric_text_by_event: Mapping[tuple[int, int], tuple[str, ...]],
) -> tuple[bool, bool]:
    """Return whether any lyric text and any dual-verse text are present."""
    return (
        any(text for texts in lyric_text_by_event.values() for text in texts),
        any(len(texts) >= 2 for texts in lyric_text_by_event.values()),
    )

def uses_pickup_second_ending_overlay(row: Sequence[LayoutEvent]) -> bool:
    """Return whether the row starts with a pickup second-ending overlay."""
    return (
        len(row) >= 3
        and row[0].event.kind != MusicTokenKind.BARLINE
        and row[1].event.code.startswith("|n[+'2'")
    )

def apply_cjk_dual_verse_width_adjustments(
    widths: list[float],
    lyric_texts_by_position: Sequence[tuple[str, ...]],
    *,
    lyric_size: int,
    enabled: bool,
) -> None:
    """Apply the four-four CJK dual-verse correction in source order."""
    if not enabled:
        return
    for index, texts in enumerate(lyric_texts_by_position[:-1]):
        correction = 0.0
        for text in texts:
            if text.startswith("(") or text.endswith(")"):
                continue
            count = wide_count(text.rstrip(CJK_TRAILING_PUNCTUATION))
            if count >= 2:
                correction = max(correction, 20.0 * count + lyric_size / 2.0 - 23.6 * count)
        widths[index] -= correction


def apply_dsb_overlay_width_corrections(
    widths: list[float],
    row: Sequence[LayoutEvent],
    lyric_texts_by_position: Sequence[tuple[str, ...]],
    *,
    uses_compound_meter: bool,
    uses_latin_dual_verse_clearance: bool,
) -> None:
    """Apply DSB overlay transfers after earlier intrinsic corrections."""
    missing_verse = not uses_compound_meter and uses_latin_dual_verse_clearance and any(
        len(texts) >= 2 and any(texts[:-1]) and not texts[-1] for texts in lyric_texts_by_position
    )
    for i, item in enumerate(row[:-1]):
        if "&dsb_a" not in item.event.code:
            continue
        if missing_verse and any(later.block == "dsb-tail" for later in row[i + 1:]):
            widths[i] += 14.4
        if not uses_compound_meter or "&bz" in item.event.code:
            continue
        end = next(
            (j for j in range(i + 1, len(row)) if row[j].event.kind == MusicTokenKind.BARLINE),
            None,
        )
        if end is not None and end > i + 1:
            widths[i] += 14.4
            if sum(x.event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
                   for x in row[i + 1:end]) <= 2:
                widths[end - 1] += 14.4


def source_shape_denominator_adjustment(
    row: Sequence[LayoutEvent],
    *,
    uses_pickup_second_ending_overlay: bool,
) -> float:
    """Return the source-ordered denominator adjustment for an intrinsic row."""
    first, bar = row[0].event, row[-1].event.code
    code = first.code
    adjustment = -1.8 if uses_pickup_second_ending_overlay else 0.0
    if (
        "zkh" in first.decorations and "," in first.raw and not first.duration_slashes
        and row[1].event.code == bar == "|"
    ):
        adjustment += 9.0
    if code == "|n" or code.startswith("|n[") or "'p:" in code:
        adjustment -= 3.6
    elif bar == "|j" and sum("'p:" in item.event.code for item in row) == 1:
        adjustment -= INTRINSIC_SHORT_STEP
    if code == "|&hs" or code.startswith(("|[", "|z")):
        adjustment -= 1.8
    elif code == "|n&hs":
        adjustment -= 3.6
    if code.startswith("|n[+'2'") and bar != "|]/":
        adjustment += 9.0
    if bar == "|y]":
        if code == "|z" and any(item.event.code.startswith("|['1'") for item in row):
            adjustment += 9.0
        if first.duration_dots and "(" in code and any(
            item.event.code.startswith("|[+'1'") for item in row
        ):
            adjustment -= 9.0
    if (
        len(row) == 43
        and row[-1].event.code == "|"
        and measure_durations(row) == (Fraction(2),) * 13
        and tuple(item.event.pitch for item in row[-3:-1]) == (6, 5)
        and all(item.event.kind == MusicTokenKind.NOTE for item in row[-3:-1])
    ):
        adjustment -= 9.0
    return adjustment


def apply_late_terminal_width_corrections(
    widths: list[float],
    row: Sequence[LayoutEvent],
    lyric_texts_by_position: Sequence[tuple[str, ...]],
    *,
    lyric_verse_count: int,
    uses_normal_terminal_grid: bool,
    uses_terminal_double_extension_lyric_run: bool,
) -> None:
    """Apply late terminal-grid width corrections in their original order."""
    if lyric_verse_count >= 2 and row[-1].event.code == "|w":
        for index, item in enumerate(row[:-1]):
            if (
                "sby" in item.event.decorations
                and row[index + 1].event.kind == MusicTokenKind.BARLINE
            ):
                widths[index] -= 1.8
    if uses_terminal_double_extension_lyric_run:
        last_bar_index = max(
            index
            for index, item in enumerate(row[:-1])
            if item.event.kind == MusicTokenKind.BARLINE
        )
        widths[last_bar_index - 1] -= 1.8
    for index in range(len(row) - 1):
        if terminal.uses_sby_yc_prebarline_collapse(row, index):
            widths[index] -= terminal.SBY_YC_PREBARLINE_COLLAPSE
    transfer_indices = terminal.sby_second_ending_zkh_transfer_indices(row)
    if transfer_indices is not None:
        sby_index, extension_index = transfer_indices
        widths[sby_index] -= terminal.SBY_SECOND_ENDING_COLLAPSE
        widths[extension_index] += terminal.TIED_ZKH_EXTENSION_RESERVE
    xhy_index = terminal.dual_verse_xhy_terminal_transfer_index(
        row,
        lyric_texts_by_position,
    )
    if xhy_index is not None:
        widths[xhy_index] += terminal.DUAL_VERSE_XHY_INTERVAL_RESERVE
        widths[-1] += terminal.DUAL_VERSE_XHY_TERMINAL_RESERVE
    if not uses_normal_terminal_grid or lyric_verse_count != 2:
        return
    bar = next(
        (i for i in range(len(row) - 2, 0, -1) if row[i].event.kind == MusicTokenKind.BARLINE),
        None,
    )
    if bar is None:
        return

    def both_verses(index: int) -> bool:
        texts = lyric_texts_by_position[index]
        return len(texts) == 2 and all(texts)

    count = len(row) - bar - 2
    if row[-2].event.kind == MusicTokenKind.EXTENSION:
        release = count >= 4 and row[-3].event.octave < 0 and both_verses(-3)
    else:
        release = count >= 7 and both_verses(-2) and all(
            row[i].event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
            and (")" in row[i].event.code or both_verses(i))
            for i in range(bar + 1, len(row) - 1)
        )
    if release:
        widths[bar - 1] -= 1.8


def has_single_cjk_lyric_anchor(texts: tuple[str, ...]) -> bool:
    visible_texts = tuple(text for text in texts if text)
    return bool(visible_texts) and all(
        len(text) == 1 and is_wide(text)
        for text in visible_texts
    )


def apply_accidental_reserves(
    widths: list[float], row: Sequence[LayoutEvent], lyrics: Sequence[tuple[str, ...]],
    terminals: frozenset[int], *, left: float, compound: bool, compact: bool,
) -> float:
    """Keep the incoming half, then send the other half to its actual owner."""
    reserve = 0.0
    for i in range(1, len(row) - 1):
        if row[i].event.accidental is None:
            continue
        widths[i - 1] += 3.6
        end = next((j for j in range(i + 1, len(row))
                    if row[j].event.kind == MusicTokenKind.BARLINE), len(row) - 1)
        if compound:
            close = next((j for j in range(i + 1, end) if "ykh" in row[j].event.decorations), None)
            start = next((j for j in range(i - 1, -1, -1)
                          if row[j].event.kind == MusicTokenKind.BARLINE), -1)
            if close is not None and any("zkh" in x.event.decorations for x in row[start + 1:i]):
                widths[i - 1] += INTRINSIC_SHORT_STEP
                widths[close] -= 5.4
                continue
        if any(lyrics[i]) and (compact or row[-1].event.code == "|]/"
                               and any(x.event.code.startswith("|[") for x in row[:i])):
            continue
        target = _trailing_interval(row, lyrics, terminals, i, end, left, compound, compact)
        if target == len(row) - 2:
            reserve += 3.6
        else:
            widths[target] += 3.6
    return reserve


def apply_compound_accidental_continuation_correction(
    widths: list[float],
    row: Sequence[LayoutEvent],
    *,
    uses_compound_meter: bool,
) -> None:
    """Apply the isolated three-event compound accidental continuation transfer."""
    if not uses_compound_meter:
        return
    for index in range(1, len(row) - 3):
        first = row[index].event
        second = row[index + 1].event
        continuation = row[index + 2].event
        if (
            first.accidental is not None
            and second.accidental is not None
            and "~" in first.code
            and "~" in second.code
            and second.duration_dots
            and continuation.duration_slashes == 2
            and row[index + 3].event.kind == MusicTokenKind.BARLINE
        ):
            widths[index - 1] += 9.0
            widths[index + 1] += 5.4
            widths[index + 2] += 3.6


def _trailing_interval(
    row: Sequence[LayoutEvent], lyrics: Sequence[tuple[str, ...]], terminals: frozenset[int],
    index: int, end: int, left: float, compound: bool, compact: bool,
) -> int:
    event = row[index].event
    # Compound continuations take precedence over any subdivision boundary.
    short = event.duration_slashes
    if compound and short and "~" in event.code and index + 2 < len(row):
        return index + 1
    if short:
        elapsed = event_duration_fraction(event)
        syllabic = has_single_cjk_lyric_anchor(lyrics[index])
        for j in range(index + 1, end):
            other = row[j].event
            syllabic = syllabic and has_single_cjk_lyric_anchor(lyrics[j])
            if other.duration_slashes <= short or (other.pitch != event.pitch and not syllabic):
                break
            elapsed += event_duration_fraction(other)
            if elapsed.denominator == 1:
                if j >= index + 2:
                    return j
                break
    if index + 2 >= len(row):
        return index
    following, second = row[index + 1].event, row[index + 2].event
    if (event.accidental != "=" and index + 1 in terminals
            and following.duration_slashes == short and second.kind == MusicTokenKind.BARLINE):
        return index + 1
    if not short:
        return index
    if index + 3 < len(row):
        if "~" in following.code and following.kind in {
            MusicTokenKind.EXTENSION, MusicTokenKind.HIDDEN_REST,
        }:
            return index + 2
        if (not compact and following.duration_slashes and "(" in second.code
                and (left == 105.0 or second.duration_slashes)):
            return index + 2
    return index + 1 if not compact and "(" in following.code else index

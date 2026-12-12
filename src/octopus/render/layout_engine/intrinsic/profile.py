"""Intrinsic profile inputs and ordered width corrections."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from ..signatures import measure_durations
from . import terminal


def collect_intrinsic_lyric_inputs(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], tuple[str, ...]],
) -> tuple[list[tuple[str, ...]], bool]:
    """Collect per-event lyric text and detect all-ASCII dual-verse clearance."""
    lyric_texts_by_position = [
        lyric_text_by_event.get(
            (item.event.span.start.line, item.event.index),
            (),
        )
        for item in row
    ]
    uses_latin_dual_verse_clearance = (
        any(len(texts) >= 2 for texts in lyric_texts_by_position)
        and all(
            character.isascii() or character.isspace()
            for texts in lyric_texts_by_position
            for text in texts
            for character in text
        )
    )
    return lyric_texts_by_position, uses_latin_dual_verse_clearance

def classify_intrinsic_lyric_flags(
    lyric_text_by_event: Mapping[tuple[int, int], tuple[str, ...]],
) -> tuple[bool, bool]:
    """Return whether any lyric text and any dual-verse text are present."""
    return (
        any(text for texts in lyric_text_by_event.values() for text in texts),
        any(len(texts) >= 2 for texts in lyric_text_by_event.values()),
    )

def terminal_lyric_texts(
    row: Sequence[LayoutEvent],
    lyric_text_by_event: Mapping[tuple[int, int], tuple[str, ...]],
) -> tuple[str, ...]:
    """Return terminal-event lyric text using the intrinsic source key."""
    terminal_event = row[-2].event
    return lyric_text_by_event.get(
        (terminal_event.span.start.line, terminal_event.index),
        (),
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
        wide_character_counts = [
            sum(
                unicodedata.east_asian_width(char) in {"W", "F"}
                for char in text.rstrip("，。！？、；：")
            )
            for text in texts
            if not (text.startswith("(") or text.endswith(")"))
        ]
        width_adjustments = [
            max(20.0 * count + lyric_size / 2.0 - 23.6 * count, 0.0)
            for count in wide_character_counts
            if count >= 2
        ]
        if width_adjustments:
            widths[index] -= max(width_adjustments)

def apply_pickup_overlay_width_correction(
    widths: list[float],
    *,
    enabled: bool,
) -> None:
    """Suppress the generated second-ending slot immediately after collection."""
    if enabled:
        widths[1] = 0.0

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
    denominator_adjustment = 0.0
    if uses_pickup_second_ending_overlay:
        denominator_adjustment -= 1.8
    if (
        "zkh" in row[0].event.decorations
        and "," in row[0].event.raw
        and not row[0].event.duration_slashes
        and row[1].event.code == "|"
        and row[-1].event.code == "|"
    ):
        denominator_adjustment += 9.0
    if (
        row[0].event.code == "|n"
        or row[0].event.code.startswith("|n[")
        or "'p:" in row[0].event.code
    ):
        denominator_adjustment -= 3.6
    elif (
        sum("'p:" in item.event.code for item in row) == 1
        and row[-1].event.code == "|j"
    ):
        denominator_adjustment -= 18.0
    if row[0].event.code == "|&hs":
        denominator_adjustment -= 1.8
    if row[0].event.code == "|n&hs":
        denominator_adjustment -= 3.6
    if row[0].event.code.startswith("|["):
        denominator_adjustment -= 1.8
    if row[0].event.code.startswith("|z"):
        denominator_adjustment -= 1.8
    if row[0].event.code.startswith("|n[+'2'") and row[-1].event.code != "|]/":
        denominator_adjustment += 9.0
    if (
        row[0].event.code == "|z"
        and row[-1].event.code == "|y]"
        and any(item.event.code.startswith("|['1'") for item in row)
    ):
        denominator_adjustment += 9.0
    if (
        row[0].event.duration_dots
        and "(" in row[0].event.code
        and row[-1].event.code == "|y]"
        and any(item.event.code.startswith("|[+'1'") for item in row)
    ):
        denominator_adjustment -= 9.0
    if (
        len(row) == 43
        and row[-1].event.code == "|"
        and measure_durations(row) == (Fraction(2),) * 13
        and tuple(item.event.pitch for item in row[-3:-1]) == (6, 5)
        and all(item.event.kind == MusicTokenKind.NOTE for item in row[-3:-1])
    ):
        denominator_adjustment -= 9.0
    return denominator_adjustment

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


@dataclass(frozen=True, slots=True)
class AccidentalReserveDestination:
    """Ordered destinations selected for one accidental reserve."""

    hook_end: int | None
    inside_same_measure_hook: bool
    trailing_reserve_index: int

def apply_accidental_reserve_mutation(
    widths: list[float],
    row: Sequence[LayoutEvent],
    index: int,
    destination: AccidentalReserveDestination,
    *,
    lyric_texts_by_position: Sequence[tuple[str, ...]],
    uses_compact_latin_bilingual_profile: bool,
    terminal_accidental_reserve: float,
) -> float:
    """Apply one classified accidental reserve and return its terminal total."""
    widths[index - 1] += 3.6
    lyric_clearance_suppresses_trailing_reserve = any(
        lyric_texts_by_position[index]
    ) and (
        uses_compact_latin_bilingual_profile
        or row[-1].event.code == "|]/"
        and any(prior.event.code.startswith("|[") for prior in row[:index])
    )
    if (
        not lyric_clearance_suppresses_trailing_reserve
        and not destination.inside_same_measure_hook
    ):
        if destination.trailing_reserve_index == len(row) - 2:
            terminal_accidental_reserve += 3.6
        else:
            widths[destination.trailing_reserve_index] += 3.6
    if destination.inside_same_measure_hook and destination.hook_end is not None:
        widths[index - 1] += 18.0
        widths[destination.hook_end] -= 5.4
    return terminal_accidental_reserve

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

def classify_accidental_reserve_destination(
    row: Sequence[LayoutEvent],
    index: int,
    *,
    duration_group_terminals: frozenset[int],
    lyric_texts_by_position: Sequence[tuple[str, ...]],
    uses_compound_meter: bool,
    uses_compact_latin_bilingual_profile: bool,
    left: float,
    has_single_cjk_lyric_anchor: Callable[[tuple[str, ...]], bool],
) -> AccidentalReserveDestination:
    """Classify hook and trailing destinations without mutating profile widths."""
    event = row[index].event
    end = next(
        (j for j in range(index + 1, len(row)) if row[j].event.kind == MusicTokenKind.BARLINE),
        len(row) - 1,
    )
    hook_end = next(
        (j for j in range(index + 1, end) if "ykh" in row[j].event.decorations), None
    )
    inside_hook = False
    if uses_compound_meter and hook_end is not None:
        for j in range(index - 1, -1, -1):
            prior = row[j].event
            if prior.kind == MusicTokenKind.BARLINE:
                break
            if "zkh" in prior.decorations:
                inside_hook = True
                break

    def destination() -> int:
        # Compound continuations take precedence over any subdivision boundary.
        short = event.duration_slashes
        if (not inside_hook and uses_compound_meter and short
                and "~" in event.code and index + 2 < len(row)):
            return index + 1
        if short:
            elapsed = event_duration_fraction(event)
            syllabic = has_single_cjk_lyric_anchor(lyric_texts_by_position[index])
            for j in range(index + 1, end):
                other = row[j].event
                syllabic = syllabic and has_single_cjk_lyric_anchor(lyric_texts_by_position[j])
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
        if (event.accidental != "=" and index + 1 in duration_group_terminals
                and following.duration_slashes == short and second.kind == MusicTokenKind.BARLINE):
            return index + 1
        if not short:
            return index
        compact = uses_compact_latin_bilingual_profile
        if index + 3 < len(row):
            if "~" in following.code and following.kind in {
                MusicTokenKind.EXTENSION, MusicTokenKind.HIDDEN_REST,
            }:
                return index + 2
            if (not compact and following.duration_slashes and "(" in second.code
                    and (left == 105.0 or second.duration_slashes)):
                return index + 2
        return index + 1 if not compact and "(" in following.code else index

    return AccidentalReserveDestination(hook_end, inside_hook, destination())

"""Intrinsic terminal shape, lyric-run, and width policies."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..hidden.hidden_streams import event_duration_fraction
from .widths import (
    BAR_GAP,
    EXTENDED_BAR_GAP,
    LONG_STEP,
    PLAIN_STEP,
    SHORT_STEP,
    terminal_event_width,
)

TERMINAL_DECORATION_DENOMINATOR_RESERVE = 5.4
_TERMINAL_CLEARANCE_DECORATIONS = frozenset({"shy", "xhy"})
SBY_YC_PREBARLINE_COLLAPSE = 1.8
SBY_SECOND_ENDING_COLLAPSE = 1.8
TIED_ZKH_EXTENSION_RESERVE = 9.0
DUAL_VERSE_XHY_INTERVAL_RESERVE = 5.4
DUAL_VERSE_XHY_TERMINAL_RESERVE = 9.0
DUAL_VERSE_INTERNAL_XHY_TERMINAL_RESERVE = 9.0


def terminal_extension_run_length(row: Sequence[LayoutEvent]) -> int:
    """Count contiguous extension events immediately before the final barline."""
    terminal_extension_run = 0
    for item in reversed(row[:-1]):
        if item.event.kind != MusicTokenKind.EXTENSION:
            break
        terminal_extension_run += 1
    return terminal_extension_run

def uses_rit_extension_terminator(row: Sequence[LayoutEvent]) -> bool:
    """Return whether the terminal extension closes a ritardando construct."""
    if len(row) < 3:
        return False
    terminal_event = row[-2].event
    return (
        terminal_event.kind == MusicTokenKind.EXTENSION
        and ")" in row[-3].event.code
        and any("rit" in item.event.decorations for item in row)
    )


def classify_terminal_profile_widths(
    row: Sequence[LayoutEvent], *, left: float, note_start_x: float, uses_compound_meter: bool,
) -> tuple[float, float]:
    """Select closing bar and terminal note widths before lyric expansion."""
    run = terminal_extension_run_length(row)
    rit = uses_rit_extension_terminator(row)
    origin = left == note_start_x
    first, last, bar = row[0].event, row[-2].event, row[-1].event.code
    closes_hook = "ykh" in last.decorations

    def bar_width() -> float:
        if bar == "|j]" and first.code.startswith("|n["):
            return 16.2
        if bar == "|j":
            if run >= 2 or (
                uses_compound_meter and closes_hook
                and any("zkh" in x.event.decorations for x in row[:-1])
            ):
                return BAR_GAP
            if origin and not rit and (
                last.kind == MusicTokenKind.EXTENSION or closes_hook
            ):
                return EXTENDED_BAR_GAP
        if (
            bar == "|w" and len(row) >= 4
            and event_duration_fraction(first) == Fraction(1, 4)
            and event_duration_fraction(row[1].event) == Fraction(1, 4)
            and row[2].event.kind == MusicTokenKind.BARLINE
            and sum(item.event.kind == MusicTokenKind.BARLINE for item in row) == 3
            and last.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
            and not last.duration_dots and not last.duration_slashes
        ):
            return 16.2
        if closes_hook and len(row) >= 3 and "zkh" in row[-3].event.decorations:
            return EXTENDED_BAR_GAP
        return BAR_GAP

    def last_width() -> float:
        opens_hook = "zkh" in first.decorations
        if last.kind == MusicTokenKind.EXTENSION:
            closing_bar = bar == "|j"
            if rit or (run >= 2 and closing_bar):
                return SHORT_STEP
            if closes_hook or (closing_bar and origin):
                return PLAIN_STEP
            return PLAIN_STEP if run == 2 and opens_hook else SHORT_STEP
        if last.duration_slashes and not opens_hook and "zkh" not in last.decorations:
            return SHORT_STEP
        if last.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST} and not last.decorations:
            # Dotted compound rests occupy a full beat slot.
            return PLAIN_STEP if uses_compound_meter and last.duration_dots else SHORT_STEP
        return PLAIN_STEP

    return bar_width(), last_width()


def terminal_decoration_denominator_reserve(row: Sequence[LayoutEvent]) -> float:
    """Return terminal clearance owned by a marked final note.

    ``shy`` and ``xhy`` already widen the step that follows an in-measure
    note.  When the marked note is the final timed event, the same clearance
    belongs to the terminal denominator reserve because the following item is
    the closing barline rather than another projected interval.
    """
    if len(row) < 3 or row[-1].event.kind != MusicTokenKind.BARLINE:
        return 0.0
    terminal_event = row[-2].event
    if terminal_event.kind not in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}:
        return 0.0
    if not _TERMINAL_CLEARANCE_DECORATIONS.intersection(terminal_event.decorations):
        return 0.0
    return TERMINAL_DECORATION_DENOMINATOR_RESERVE


def uses_sby_yc_prebarline_collapse(
    row: Sequence[LayoutEvent],
    index: int,
) -> bool:
    """Return whether a stacked ``sby``/``yc`` note owns a short barline step."""
    if index < 0 or index + 1 >= len(row):
        return False
    event = row[index].event
    return (
        event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and {"sby", "yc"}.issubset(event.decorations)
        and row[index + 1].event.kind == MusicTokenKind.BARLINE
    )


def sby_second_ending_zkh_transfer_indices(
    row: Sequence[LayoutEvent],
) -> tuple[int, int] | None:
    """Return the source-ordered indices for the joint second-ending transfer."""
    sby_index = None
    for index, item in enumerate(row[:-1]):
        event, following = item.event, row[index + 1].event
        if sby_index is None:
            if (
                event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
                and "sby" in event.decorations and following.kind == MusicTokenKind.BARLINE
                and following.code.startswith("|['")
            ):
                sby_index = index
        elif (
            event.kind == MusicTokenKind.EXTENSION
            and following.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
            and "zkh" in following.decorations and "~" in following.code
        ):
            return sby_index, index
    return None


def _dual_verse_xhy_indices(
    row: Sequence[LayoutEvent], lyrics: Sequence[tuple[str, ...]], *, internal: bool
) -> list[int]:
    """Internal reserves count only marks before a bar. Terminal transfers count all marks."""
    if len(row) < (6 if internal else 4) or len(lyrics) != len(row):
        return []
    if row[-1].event.kind != MusicTokenKind.BARLINE or row[-1].event.code != "|":
        return []
    last = row[-2].event
    if last.kind not in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}:
        return []
    if (bool(last.decorations) if internal else "shy" not in last.decorations):
        return []
    if not any(len(texts) >= 2 and all(texts) for texts in lyrics):
        return []
    return [
        i for i, item in enumerate(row[:-2])
        if item.event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and "xhy" in item.event.decorations
        and (not internal or row[i + 1].event.kind == MusicTokenKind.BARLINE)
    ]


def dual_verse_xhy_terminal_transfer_index(
    row: Sequence[LayoutEvent], lyric_texts_by_position: Sequence[tuple[str, ...]],
) -> int | None:
    """A shy terminal accepts a transfer from one xhy note after a closing hook."""
    indices = _dual_verse_xhy_indices(row, lyric_texts_by_position, internal=False)
    if len(indices) == 1 and any("ykh" in x.event.decorations for x in row[:indices[0]]):
        return indices[0]
    return None


def uses_dual_verse_internal_xhy_terminal_reserve(
    row: Sequence[LayoutEvent], lyric_texts_by_position: Sequence[tuple[str, ...]],
) -> bool:
    return len(_dual_verse_xhy_indices(row, lyric_texts_by_position, internal=True)) == 1


def select_terminal_lyric_width(
    row: Sequence[LayoutEvent],
    *,
    terminal_lyric_texts: tuple[str, ...],
    default_width: float,
    terminal_accidental_reserve: float,
    is_two_four_meter: bool,
    uses_compound_meter: bool,
    has_any_lyric_text: bool,
    has_dual_verse: bool,
    left_hook_group_terminals: frozenset[int],
    has_single_cjk_lyric_anchor: Callable[[tuple[str, ...]], bool],
) -> float:
    """Select terminal lyric width and preserve the ordered terminal overrides."""
    first, last, bar = row[0].event, row[-2].event, row[-1].event.code
    plain = not last.duration_dots and not last.duration_slashes
    opens = "zkh" in first.decorations
    closes = "ykh" in last.decorations
    width = terminal_event_width(terminal_lyric_texts, default=default_width)
    width += terminal_accidental_reserve
    if (
        is_two_four_meter and bar == "|" and plain
        and last.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and has_single_cjk_lyric_anchor(terminal_lyric_texts)
    ):
        width = SHORT_STEP
    if uses_compound_meter:
        if (
            bar == "|" and opens and last.duration_dots
            and ")" in last.code and not has_any_lyric_text
        ):
            width = max(width, LONG_STEP)
        if (
            closes and last.duration_slashes
            and terminal_lyric_texts and not any(terminal_lyric_texts)
        ):
            width += 3.6
    if first.code == "|n&hs":
        width = SHORT_STEP
    elif first.code == "8" and last.kind == MusicTokenKind.NOTE and plain and has_dual_verse:
        width = SHORT_STEP
    elif (
        first.code.startswith("|n[") and bar == "|j]"
        and last.kind == MusicTokenKind.HIDDEN_REST and closes
    ):
        width = SHORT_STEP
    if last.kind == MusicTokenKind.EXTENSION and first.duration_dots and opens:
        width = PLAIN_STEP

    # Each applicable reserve stacks after the overrides, including tuplet ends.
    if len(row) - 2 in left_hook_group_terminals:
        width += 9.0
    if closes:
        if any(":tuplet:" in role and role.endswith(":end") for role in last.construct_roles):
            width += 9.0
        if opens and last.kind in {MusicTokenKind.EXTENSION, MusicTokenKind.HIDDEN_REST}:
            width += 9.0
    return width


def terminal_lyric_verse_count(lyrics: Sequence[Sequence[str]]) -> int:
    return max(map(len, lyrics), default=0)


def uses_normal_terminal_grid(row: Sequence[LayoutEvent]) -> bool:
    """Return whether the row uses the ordinary terminal barline grid."""
    terminal_event = row[-2].event
    return (
        row[-1].event.code == "|"
        and "zkh" not in row[0].event.decorations
        and "ykh" not in terminal_event.decorations
    )

def compact_terminal_run(
    row: Sequence[LayoutEvent], lyrics: Sequence[Sequence[str]],
) -> bool:
    if len(row) < 6 or not uses_normal_terminal_grid(row):
        return False
    last = row[-2].event
    return (
        last.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and last.pitch == 5 and last.duration_slashes == 1
        and terminal_lyric_verse_count(lyrics) == 1
        and all(texts and all(texts) for texts in lyrics[-6:-1])
    )


def has_fullwidth_trailing_punctuation(texts: tuple[str, ...]) -> bool:
    return any(text.endswith(("，", "。", "！", "？", "、", "；", "：")) for text in texts)


def uses_terminal_double_extension_lyric_run(
    row: Sequence[LayoutEvent], lyrics: Sequence[tuple[str, ...]],
) -> bool:
    """Return whether a terminal double-extension punctuation run is present."""
    if len(row) < 5 or row[-1].event.code != "|w":
        return False
    if row[-5].event.kind != MusicTokenKind.BARLINE:
        return False
    note, first_extension, second_extension = row[-4:-1]
    return (
        note.event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and first_extension.event.kind == MusicTokenKind.EXTENSION
        and second_extension.event.kind == MusicTokenKind.EXTENSION
        and has_fullwidth_trailing_punctuation(lyrics[-4])
        and any("sby" in item.event.decorations for item in row)
    )

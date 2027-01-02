"""Intrinsic terminal shape, lyric-run, and width policies."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ...core.lyric_text import CJK_TRAILING_PUNCTUATION, has_single_cjk_lyric_anchor
from ..hidden.hidden_streams import event_duration_fraction
from ..rows.row_signatures import RowLyrics, ascii_lyrics
from ..streams import beat_duration, first_meter, is_compound_meter
from .widths import (
    BAR_GAP,
    EXTENDED_BAR_GAP,
    LONG_STEP,
    PLAIN_STEP,
    SHORT_STEP,
    terminal_event_width,
)

_PITCHED = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
TERMINAL_DECORATION_DENOMINATOR_RESERVE = 5.4
_TERMINAL_CLEARANCE_DECORATIONS = frozenset({"shy", "xhy"})
SBY_YC_PREBARLINE_COLLAPSE = 1.8
SBY_SECOND_ENDING_COLLAPSE = 1.8
TIED_ZKH_EXTENSION_RESERVE = 9.0
DUAL_VERSE_XHY_INTERVAL_RESERVE = 5.4
DUAL_VERSE_XHY_TERMINAL_RESERVE = 9.0


class IntrinsicRow:
    """Row-local facts shared by width selection, grace spacing and projection."""

    def __init__(self, row: Sequence[LayoutEvent], lyrics: RowLyrics, time_sig: str) -> None:
        self.lyrics = lyrics
        self.verses = max(map(len, lyrics), default=0)
        self.latin_clearance = self.verses >= 2 and ascii_lyrics(lyrics)
        self.meter = first_meter(time_sig)
        self.compound = is_compound_meter(self.meter)
        self.beat = beat_duration(self.compound)
        last = row[-2].event
        self.opens = "zkh" in row[0].event.decorations
        self.closes = "ykh" in last.decorations
        self.normal = row[-1].event.code == "|" and not self.opens and not self.closes
        self.compact_terminal = (
            not self.compound and self.normal and self.verses == 1 and len(row) >= 6
            and last.kind in _PITCHED and last.pitch == 5 and last.duration_slashes == 1
            and all(texts and all(texts) for texts in lyrics[-6:-1])
        )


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
    return (
        len(row) >= 3 and row[-2].event.kind == MusicTokenKind.EXTENSION
        and ")" in row[-3].event.code
        and any("rit" in item.event.decorations for item in row)
    )


def classify_terminal_profile_widths(
    row: Sequence[LayoutEvent], analysis: IntrinsicRow, *, left: float, note_start_x: float,
) -> tuple[float, float]:
    """Select closing bar and terminal note widths before lyric expansion."""
    run = terminal_extension_run_length(row)
    rit = uses_rit_extension_terminator(row)
    origin = left == note_start_x
    first, last, bar = row[0].event, row[-2].event, row[-1].event.code

    def bar_width() -> float:
        if bar == "|j]" and first.code.startswith("|n["):
            return 16.2
        if bar == "|j":
            if run >= 2 or (
                analysis.compound and analysis.closes
                and any("zkh" in x.event.decorations for x in row[:-1])
            ):
                return BAR_GAP
            if origin and not rit and (
                last.kind == MusicTokenKind.EXTENSION or analysis.closes
            ):
                return EXTENDED_BAR_GAP
        if (
            bar == "|w" and len(row) >= 4
            and event_duration_fraction(first) == Fraction(1, 4)
            and event_duration_fraction(row[1].event) == Fraction(1, 4)
            and row[2].event.kind == MusicTokenKind.BARLINE
            and sum(item.event.kind == MusicTokenKind.BARLINE for item in row) == 3
            and last.kind in _PITCHED
            and not last.duration_dots and not last.duration_slashes
        ):
            return 16.2
        if analysis.closes and len(row) >= 3 and "zkh" in row[-3].event.decorations:
            return EXTENDED_BAR_GAP
        return BAR_GAP

    def last_width() -> float:
        if last.kind == MusicTokenKind.EXTENSION:
            closing_bar = bar == "|j"
            if rit or (run >= 2 and closing_bar):
                return SHORT_STEP
            plain = analysis.closes or (closing_bar and origin) or (run == 2 and analysis.opens)
            return PLAIN_STEP if plain else SHORT_STEP
        if last.duration_slashes and not analysis.opens and "zkh" not in last.decorations:
            return SHORT_STEP
        if last.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST} and not last.decorations:
            # Dotted compound rests occupy a full beat slot.
            return PLAIN_STEP if analysis.compound and last.duration_dots else SHORT_STEP
        return PLAIN_STEP

    return bar_width(), last_width()


def terminal_decoration_denominator_reserve(row: Sequence[LayoutEvent]) -> float:
    """At the final note the denominator owns the slide clearance instead of an interval."""
    if len(row) >= 3 and row[-1].event.kind == MusicTokenKind.BARLINE:
        last = row[-2].event
        if last.kind in _PITCHED and _TERMINAL_CLEARANCE_DECORATIONS.intersection(last.decorations):
            return TERMINAL_DECORATION_DENOMINATOR_RESERVE
    return 0.0


def uses_sby_yc_prebarline_collapse(row: Sequence[LayoutEvent], index: int) -> bool:
    """Return whether a stacked ``sby``/``yc`` note owns a short barline step."""
    if index < 0 or index + 1 >= len(row):
        return False
    event = row[index].event
    return (
        event.kind in _PITCHED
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
                event.kind in _PITCHED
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


def dual_verse_xhy_reserve(
    row: Sequence[LayoutEvent], lyrics: Sequence[tuple[str, ...]],
) -> tuple[int | None, float]:
    """Return the optional interval owner and the additional terminal width."""
    if (len(row) < 4 or len(lyrics) != len(row)
            or row[-1].event.kind != MusicTokenKind.BARLINE or row[-1].event.code != "|"):
        return None, 0.0
    last = row[-2].event
    internal = not last.decorations
    if last.kind not in _PITCHED or not (internal or "shy" in last.decorations):
        return None, 0.0
    if (internal and len(row) < 6) or not any(len(t) >= 2 and all(t) for t in lyrics):
        return None, 0.0
    # Plain endings count only pre-barline slides. A shy ending counts every slide.
    indices = [
        i for i, item in enumerate(row[:-2])
        if item.event.kind in _PITCHED and "xhy" in item.event.decorations
        and (not internal or row[i + 1].event.kind == MusicTokenKind.BARLINE)
    ]
    if len(indices) == 1:
        if internal:
            return None, DUAL_VERSE_XHY_TERMINAL_RESERVE
        if any("ykh" in x.event.decorations for x in row[:indices[0]]):
            return indices[0], DUAL_VERSE_XHY_TERMINAL_RESERVE
    return None, 0.0


def select_terminal_lyric_width(
    row: Sequence[LayoutEvent],
    analysis: IntrinsicRow,
    *,
    default_width: float,
    terminal_accidental_reserve: float,
    has_any_lyric_text: bool,
    has_dual_verse: bool,
    left_hook_group_terminals: frozenset[int],
) -> float:
    """Select terminal lyric width and preserve the ordered terminal overrides."""
    first, last, bar = row[0].event, row[-2].event, row[-1].event.code
    plain = not last.duration_dots and not last.duration_slashes
    opens, closes = analysis.opens, analysis.closes
    terminal_lyric_texts = analysis.lyrics[-2]
    width = terminal_event_width(terminal_lyric_texts, default=default_width)
    width += terminal_accidental_reserve
    if (analysis.meter == (2, 4) and bar == "|" and plain and last.kind in _PITCHED
            and has_single_cjk_lyric_anchor(terminal_lyric_texts)):
        width = SHORT_STEP
    if analysis.compound:
        if (bar == "|" and opens and last.duration_dots and ")" in last.code
                and not has_any_lyric_text):
            width = max(width, LONG_STEP)
        if (closes and last.duration_slashes and terminal_lyric_texts
                and not any(terminal_lyric_texts)):
            width += 3.6
    if (first.code == "|n&hs"
            or first.code == "8" and last.kind == MusicTokenKind.NOTE and plain and has_dual_verse
            or first.code.startswith("|n[") and bar == "|j]"
            and last.kind == MusicTokenKind.HIDDEN_REST and closes):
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


def has_fullwidth_trailing_punctuation(texts: Sequence[str]) -> bool:
    return any(text.endswith(tuple(CJK_TRAILING_PUNCTUATION)) for text in texts)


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
        note.event.kind in _PITCHED
        and first_extension.event.kind == MusicTokenKind.EXTENSION
        and second_extension.event.kind == MusicTokenKind.EXTENSION
        and has_fullwidth_trailing_punctuation(lyrics[-4])
        and any("sby" in item.event.decorations for item in row)
    )

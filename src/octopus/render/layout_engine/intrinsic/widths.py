"""Intrinsic event-width models, lyric metrics, and profile assembly."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ...core.source_timing import duration_marker_in_event

# Intrinsic natural units (WIDTH_RULES U-1/U-2). Keep measured decimals
# literal so converting from grid units cannot introduce rounding differences.
SHORT_STEP = 18.0
PLAIN_STEP = 27.0
LONG_STEP = 36.0
BAR_GAP = 25.2
EXTENDED_BAR_GAP = 34.2

# Dynamic and ornament overlays retain the plain bar gap. Hooks, accent
# reserves and terminal releases have separate ownership (E1–E3, J/Q/S/T).
_RESTS = frozenset({MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST})
_OVERLAY_DECORATIONS = frozenset({
    "f", "ff", "fff", "mf", "mp", "p", "pp", "ppp", "sby", "shy", "xhy",
    "sby3", "sby5", "sby7", "shy3", "shy4", "shy6",
})


@dataclass(frozen=True, slots=True)
class IntrinsicWidthContext:
    """Row-level structural flags used for each intrinsic interval."""

    duration_group_members: frozenset[int]
    duration_group_terminals: frozenset[int]
    lyric_size: int
    connector_split_positions: frozenset[int] = frozenset()
    left_hook_group_terminals: frozenset[int] = frozenset()
    row_spanning_hooks: bool = False
    uses_compact_latin_bilingual_profile: bool = False
    uses_latin_dual_verse_clearance: bool = False
    uses_compound_meter: bool = False
    shares_barline_columns: bool = False
    lyric_host_positions: frozenset[int] = frozenset()

def _lyric_counts(text: str) -> tuple[str, int, int]:
    text = text.rstrip("，。！？、；：")
    wide = sum(unicodedata.east_asian_width(c) in {"W", "F"} for c in text if not c.isspace())
    return text, sum(c.isascii() for c in text), wide


def lyric_clearance(
    texts: Sequence[str],
    *,
    lyric_size: int,
) -> tuple[float, bool, bool]:
    """Return width, long-ASCII flag, and parenthetical-wide flag for lyric texts."""
    widths: list[tuple[float, bool, bool]] = []
    for text in texts:
        text, ascii_characters, wide_characters = _lyric_counts(text)
        has_long_ascii = ascii_characters >= 3
        has_parenthetical_wide = (
            wide_characters > 0
            and (text.startswith("(") or text.endswith(")"))
        )
        width = 10.0 * ascii_characters if has_long_ascii else 0.0
        width += 20.0 * (len(text) - len(text.rstrip("\u3000")))
        if has_parenthetical_wide:
            enclosure_width = (
                20.0 * (wide_characters + 1)
                if text.startswith("(") and text.endswith(")")
                else 20.0 * wide_characters + 10.0 * ascii_characters
            )
            width = max(width, enclosure_width)
        if wide_characters and (has_long_ascii or wide_characters >= 2):
            width += max(
                23.6 * wide_characters,
                20.0 * wide_characters + lyric_size / 2.0,
            )
        widths.append((width, has_long_ascii, has_parenthetical_wide))
    return max(widths, default=(0.0, False, False))

def terminal_event_width(texts: Sequence[str], *, default: float) -> float:
    """Return the maximum terminal width implied by lyric text or a default."""
    widths = [default]
    for text in texts:
        text, ascii_characters, wide_characters = _lyric_counts(text)
        if ascii_characters >= 3:
            widths.append(10.0 * ascii_characters)
        if wide_characters >= 2:
            widths.append(20.0 * wide_characters)
    return max(widths)

def intrinsic_event_width(
    row: Sequence[LayoutEvent],
    index: int,
    *,
    lyric_texts: tuple[str, ...],
    next_lyric_texts: tuple[str, ...],
    context: IntrinsicWidthContext,
) -> float:
    """Return one intrinsic interval width while preserving source branch order."""
    compact = context.uses_compact_latin_bilingual_profile
    compound = context.uses_compound_meter
    grouped = (
        index in context.duration_group_members and index not in context.duration_group_terminals
    )
    event, next_event = row[index].event, row[index + 1].event
    next_bar = next_event.kind == MusicTokenKind.BARLINE
    opens_hook = "zkh" in next_event.decorations
    if event.kind == MusicTokenKind.BARLINE:
        code = event.code
        meter = "'p:" in code
        if index == 0 and (code in {"|n", "|n&hs"} or code.startswith("|n[")):
            width = 0.0
        elif index == 0 and code.startswith("|[") and opens_hook:
            width = EXTENDED_BAR_GAP
        elif meter:
            width = 43.2 if index else (PLAIN_STEP if opens_hook else SHORT_STEP)
        else:
            extended = opens_hook and ("bc" in next_event.decorations or compound)
            width = EXTENDED_BAR_GAP if extended else BAR_GAP
        if (
            meter and row[-1].event.code != "|w"
            and any("'p:" in prior.event.code for prior in row[:index])
            and sum(x.event.kind in _RESTS for x in row[:-1]) < 6
            and not (row[-1].event.code == "|]/" and any(
                "zkh" in later.event.decorations for later in row[index + 1:]
            ))
        ):
            width += 9.0
    elif _uses_closed_extension_reserve(row, index, context=context):
        width = 45.0
    elif (
        next_event.code == "|w"
        and event.kind == MusicTokenKind.EXTENSION
        and "ykh" in event.decorations
    ):
        width = SHORT_STEP
    elif (next_bar and set(event.decorations) <= {"yc", "rit"} | _OVERLAY_DECORATIONS
          and (context.shares_barline_columns or set(event.decorations) <= {"yc", "rit"}
               or index > 0 and row[index - 1].event.kind in _RESTS)):
        dotted = event.duration_dots and (
            any(lyric_texts) or context.row_spanning_hooks
            or compound and (")" in event.code or event.kind in _RESTS
                             or not _inside_dsb_block(row, index))
        )
        width = EXTENDED_BAR_GAP if dotted else BAR_GAP
    elif (
        event.kind == MusicTokenKind.EXTENSION
        and opens_hook
        and (
            index + 2 < len(row)
            and "ykh" in row[index + 2].event.decorations
            or (
                row[-1].event.code == "|]/"
                and sum("'p:" in item.event.code for item in row) >= 2
            )
        )
    ):
        width = LONG_STEP
    elif duration_marker_in_event(event, "~"):
        width = SHORT_STEP
    elif event.code == "8" and opens_hook:
        width = LONG_STEP
    elif any(
        ":tuplet:" in role and role.endswith((":start", ":inside"))
        for role in event.construct_roles
    ):
        width = SHORT_STEP
    elif (
        event.duration_dots
        and event.duration_slashes
        and any(lyric_texts)
        and next_event.kind in _RESTS
    ):
        width = LONG_STEP
    elif grouped:
        width = PLAIN_STEP if event.duration_dots else SHORT_STEP
    elif event.duration_dots and not event.duration_slashes:
        width = LONG_STEP
    else:
        width = PLAIN_STEP
    if compound and "shy" in event.decorations and event.duration_dots:
        width += 5.4
    if "zkh" in event.decorations and not grouped:
        width += 7.2 if next_bar else 9.0
    if "ykh" in event.decorations:
        width += 7.2 if next_bar else 9.0
    # Accent-mark trailing reserves (oracle-decoded on Half-Pot-of-Yarn p1):
    # a shy/xhy note holds extra space before the following step — five-point-
    # four inside the measure, three-point-six across a barline.  Compound
    # meters keep their own dotted-shy rule above.
    if (
        not compound
        and event.kind in {MusicTokenKind.NOTE, MusicTokenKind.REST}
        and ("shy" in event.decorations or "xhy" in event.decorations)
    ):
        width += 3.6 if next_bar else 5.4
    if index in context.connector_split_positions:
        width += 9.0
    if index in context.left_hook_group_terminals:
        width += 9.0
    if (
        "(" in event.code
        and ")" in next_event.code
        and any(text.startswith("\u3000") for text in lyric_texts)
    ):
        width += context.lyric_size * 2.0 / 3.0
    lyric_size = context.lyric_size
    lyric_width, long_ascii, enclosed = lyric_clearance(lyric_texts, lyric_size=lyric_size)
    if (compact or context.uses_latin_dual_verse_clearance) and len(lyric_texts) >= 2:
        last_width, last_long, _ = lyric_clearance((lyric_texts[-1],), lyric_size=lyric_size)
        # The enclosure flag still belongs to the full set of verses.
        if (
            (index == 0 and last_long)
            or (next_event.kind == MusicTokenKind.HIDDEN_REST and (compact or last_long))
            or (not compact and "(" in event.code and ")" in next_event.code)
            or (last_long and len(next_lyric_texts) >= 2
                and lyric_clearance(next_lyric_texts[-1:], lyric_size=lyric_size)[0]
                >= lyric_clearance(next_lyric_texts[:1], lyric_size=lyric_size)[0])
            or (compact and long_ascii and next_bar and index > 0
                and row[index - 1].event.kind not in _RESTS | {MusicTokenKind.EXTENSION})
        ):
            lyric_width, long_ascii = last_width, last_long
    if (
        compact and event.duration_slashes and "~" in event.code
        and not any("&dsb_a" in later.event.code for later in row[index + 1:])
    ) or (long_ascii and next_event.code.startswith("|z")):
        lyric_width = min(lyric_width, 30.0)
    if (long_ascii or enclosed) and (
        index in context.duration_group_terminals
        or (event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
            and not event.duration_slashes)
    ):
        lyric_width += 7.2 if next_bar or ")" in event.code and event.duration_dots else 9.0
    return max(width, lyric_width)


def _inside_dsb_block(row: Sequence[LayoutEvent], index: int) -> bool:
    """Return whether the event sits inside an open ``{dsb ...}`` block.

    A block opens at the barline carrying the ``&dsb_a`` anchor and stays
    open across consecutive ``dsb-tail`` barlines; the first ordinary
    barline before the event (with no anchor further back) ends it.
    """
    for position in range(index - 1, -1, -1):
        item = row[position]
        if item.event.kind != MusicTokenKind.BARLINE:
            continue
        if "&dsb_a" in (item.event.code or ""):
            return True
        if item.block != "dsb-tail":
            return False
    return False


def is_closed_extension_span(row: Sequence[LayoutEvent], index: int) -> bool:
    """Return whether an extension has the legacy closed-span syntax."""
    return _closed_extension_span_indices(row, index) is not None


def _closed_extension_span_indices(
    row: Sequence[LayoutEvent],
    index: int,
) -> tuple[int, int] | None:
    if row[index].event.kind == MusicTokenKind.EXTENSION:
        host_index = index - 1
        closing_index = index + 1
    elif index + 2 < len(row) and row[index + 1].event.kind == MusicTokenKind.EXTENSION:
        host_index = index
        closing_index = index + 2
    else:
        return None
    if host_index < 0 or closing_index >= len(row):
        return None
    host_code = row[host_index].event.code
    opening_count = host_code.count("(")
    closing_count = row[closing_index].event.code.count(")")
    if not (
        0 < closing_count <= opening_count
        and "zkh" not in row[host_index].event.decorations
        and (opening_count >= 2 or "'" in row[host_index].event.code)
    ):
        return None
    return host_index, closing_index


def _uses_closed_extension_reserve(
    row: Sequence[LayoutEvent],
    index: int,
    *,
    context: IntrinsicWidthContext,
) -> bool:
    """Admit the 45-unit span reserve only for lyric/shared projection owners."""
    indices = _closed_extension_span_indices(row, index)
    if indices is None:
        return False
    host_index, _closing_index = indices
    return (
        context.shares_barline_columns
        or host_index in context.lyric_host_positions
    )


def closed_extension_terminal_release(
    row: Sequence[LayoutEvent],
    lyric_texts_by_position: Sequence[tuple[str, ...]],
    *,
    shares_barline_columns: bool,
) -> float:
    """Return interior span width released into the terminal filler budget."""
    if shares_barline_columns:
        return 0.0
    return 18.0 * sum(
        1 for i in range(len(row) - 1)
        if (span := _closed_extension_span_indices(row, i)) is not None
        and (span[0] >= len(lyric_texts_by_position) or not any(lyric_texts_by_position[span[0]]))
    )


def assemble_intrinsic_widths(
    row: Sequence[LayoutEvent],
    lyric_texts_by_position: Sequence[tuple[str, ...]],
    *,
    duration_group_members: frozenset[int],
    duration_group_terminals: frozenset[int],
    lyric_size: int,
    connector_split_positions: frozenset[int],
    left_hook_group_terminals: frozenset[int],
    row_spanning_hooks: bool,
    uses_compact_latin_bilingual_profile: bool,
    uses_latin_dual_verse_clearance: bool,
    uses_compound_meter: bool,
    shares_barline_columns: bool = False,
) -> list[float]:
    """Assemble widths for every non-terminal event interval in source order."""
    context = IntrinsicWidthContext(
        duration_group_members=duration_group_members,
        duration_group_terminals=duration_group_terminals,
        lyric_size=lyric_size,
        connector_split_positions=connector_split_positions,
        left_hook_group_terminals=left_hook_group_terminals,
        row_spanning_hooks=row_spanning_hooks,
        uses_compact_latin_bilingual_profile=uses_compact_latin_bilingual_profile,
        uses_latin_dual_verse_clearance=uses_latin_dual_verse_clearance,
        uses_compound_meter=uses_compound_meter,
        shares_barline_columns=shares_barline_columns,
        lyric_host_positions=frozenset(
            index for index, texts in enumerate(lyric_texts_by_position) if any(texts)
        ),
    )
    return [
        intrinsic_event_width(
            row,
            index,
            lyric_texts=lyric_texts_by_position[index],
            next_lyric_texts=lyric_texts_by_position[index + 1],
            context=context,
        )
        for index in range(len(row) - 1)
    ]

__all__ = [
    "IntrinsicWidthContext",
    "assemble_intrinsic_widths",
    "closed_extension_terminal_release",
    "intrinsic_event_width",
    "is_closed_extension_span",
    "lyric_clearance",
    "terminal_event_width",
]

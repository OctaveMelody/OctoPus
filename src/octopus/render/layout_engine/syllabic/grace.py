"""Grace timing and additive reserve planning for syllabic rows."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from fractions import Fraction

from octopus.render.core.layout_types import LayoutEvent
from octopus.render.layout_engine.hidden.hidden_streams import (
    event_duration_fraction as _event_duration_fraction,
)
from octopus.render.layout_engine.lyrics.lyric_selection import (
    fixed_lyric_connector_positions as _fixed_lyric_connector_positions,
)

from ....parser.ast import MusicTokenKind
from ..rows.row_signatures import row_event_onsets, row_lyric_profiles
from ..shared_measure.slicing import row_barline_indices
from .models import (
    SyllabicGraceReserveState,
    SyllabicGraceState,
    SyllabicProfileState,
    SyllabicRowRequest,
)


def build_syllabic_grace_state(
    request: SyllabicRowRequest,
    profile_state: SyllabicProfileState,
) -> SyllabicGraceState | None:
    reserve_state = _build_grace_reserve_state(request, profile_state)
    return _build_grace_timeline_state(request, profile_state, reserve_state)


def uses_hidden_rest_led_internal_zkh_reserve_release(
    row: Sequence[LayoutEvent],
    index: int,
) -> bool:
    """Identify the first-ending hidden-rest-led hook without its legacy reserve.

    A first-ending opener historically enabled the dotted-hook reserve for every
    internal ``zkh`` event.  The source topology represented by a zero-duration
    hidden-rest sentinel immediately followed by a one-slash tied hook does not
    retain that reserve; the hook's normal event width remains authoritative.
    """
    if index <= 0 or index >= len(row) - 1:
        return False
    opener = row[0].event
    predecessor = row[index - 1].event
    event = row[index].event
    return (
        opener.kind == MusicTokenKind.BARLINE
        and opener.code.startswith("|n[")
        and predecessor.kind == MusicTokenKind.HIDDEN_REST
        and predecessor.code == "8"
        and _event_duration_fraction(predecessor) == 0
        and event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and event.duration_slashes == 1
        and "zkh" in event.decorations
        and "~" in event.code
    )


def _build_grace_reserve_state(
    request: SyllabicRowRequest,
    profile_state: SyllabicProfileState,
) -> SyllabicGraceReserveState:
    """Compute grace-note reserve positions for one row.

    Detects the REF-decoded grace shapes (compound half-beat spanning hooks,
    leading-hook DSB tails, repeated-extension hook openers via the ``zkh``
    decoration signature) and records where leading/dotted/DSB-anchor reserves must
    be inserted so grace notes land on their reference columns."""
    row = request.row
    lyric_text_by_event = request.lyric_text_by_event
    grace_host_indices = request.grace_host_indices
    grace_raw_by_host = request.grace_raw_by_host
    intrinsic_width = profile_state.intrinsic_width
    uses_compound_half_beat_spanning_hook = profile_state.uses_compound_half_beat_spanning_hook
    uses_leading_hook_dsb_tail_grid = profile_state.uses_leading_hook_dsb_tail_grid
    uses_repeated_extension_hook_opener = (
        "zkh" in row[0].event.decorations
        and len(row) >= 6
        and len(row) % 3 == 0
        and all(
            tuple(item.event.kind for item in row[index : index + 3])
            == (
                MusicTokenKind.NOTE,
                MusicTokenKind.EXTENSION,
                MusicTokenKind.BARLINE,
            )
            for index in range(0, len(row), 3)
        )
    )
    high_double_hook_reserve = (
        (9.0 if any("ykh" in item.event.code for item in row[1:]) else 18.0)
        if "zkh" in row[0].event.decorations
        and row[0].event.duration_slashes == 2
        and row[0].event.octave > 1
        else 0.0
    )
    uses_leading_accidental_double_extension_grid = (
        row[0].event.accidental is not None
        and row[0].event.code.count("(") == 0
        and row[0].event.duration_slashes == 1
        and len(row) >= 4
        and row[-3].event.kind == MusicTokenKind.EXTENSION
        and row[-2].event.kind == MusicTokenKind.EXTENSION
        and row[-1].event.kind == MusicTokenKind.BARLINE
    )
    leading_accidental_reserve = 2.0 * 3.6 if uses_leading_accidental_double_extension_grid else 0.0
    if uses_repeated_extension_hook_opener or uses_compound_half_beat_spanning_hook:
        intrinsic_width += 9.0
    intrinsic_width += high_double_hook_reserve
    if uses_leading_accidental_double_extension_grid:
        intrinsic_width += leading_accidental_reserve + 9.0
    if uses_leading_hook_dsb_tail_grid:
        intrinsic_width += 9.0
    uses_lyricless_full_row_hook = (
        "zkh" in row[0].event.decorations
        and "ykh" in row[-2].event.decorations
        and row[0].event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and row[1].event.kind == MusicTokenKind.BARLINE
        and row[-1].event.code == "|w"
        and not any(text for texts in lyric_text_by_event.values() for text in texts)
    )
    if uses_lyricless_full_row_hook:
        intrinsic_width += 9.0
    uses_dotted_leading_hook = (
        row[0].event.duration_dots
        and "zkh" in row[0].event.decorations
        and any("ykh" in item.event.decorations for item in row[1:-2])
    )
    if uses_dotted_leading_hook:
        intrinsic_width += 9.0
    hook_closing_hidden_positions = tuple(
        index
        for index, item in enumerate(row[1:-1], start=1)
        if item.event.kind == MusicTokenKind.HIDDEN_REST and "ykh" in item.event.decorations
    )
    uses_tied_hidden_hook_closing_run = (
        row[-1].event.code == "|y]"
        and bool(hook_closing_hidden_positions)
        and any(
            item.event.duration_dots and "~" in item.event.code
            for item in row[: hook_closing_hidden_positions[0]]
        )
        and any(
            item.event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
            for item in row[hook_closing_hidden_positions[-1] + 1 : -1]
        )
    )
    hidden_hook_closing_reserve_positions = frozenset(
        {hook_closing_hidden_positions[0]} if uses_tied_hidden_hook_closing_run else ()
    )
    # A tied zkh note continues into the following note, so the hook's
    # opening gap is absorbed by the tie and no pre-reserve is added.  The
    # corpus census of every dotted-hook reserve site (seven rows) shows the
    # +9 present for all untied openers and absent for the single tied one
    # (Horizon p1 row `6,/&zkh~`, which otherwise over-advances by 9 units).
    dotted_hook_reserve_positions = (
        frozenset(
            index
            for index, item in enumerate(row[:-1])
            if index > 0
            and "zkh" in item.event.decorations
            and not uses_hidden_rest_led_internal_zkh_reserve_release(row, index)
            and (item.event.duration_dots or row[0].event.code.startswith("|n["))
        )
        | hidden_hook_closing_reserve_positions
    )
    intrinsic_width += 9.0 * len(dotted_hook_reserve_positions)
    dsb_anchor_reserve_positions = frozenset(
        index + 1
        for index, item in enumerate(row[:-1])
        if "&dsb_a" in item.event.code
        and "&bz" not in item.event.code
        and (row[-1].event.code == "|j" or uses_leading_hook_dsb_tail_grid)
        and (
            row[-2].event.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
            or uses_leading_hook_dsb_tail_grid
            and row[-2].event.kind == MusicTokenKind.EXTENSION
        )
    )
    intrinsic_width += 14.4 * len(dsb_anchor_reserve_positions)
    if any(
        sum(char in "1234567" for char in raw) == 1 for raw in (grace_raw_by_host or {}).values()
    ) and not any(text for texts in lyric_text_by_event.values() for text in texts):
        intrinsic_width += 9.0
    if row[0].event.index in grace_host_indices and row[0].event.duration_dots:
        intrinsic_width -= 9.0
    return SyllabicGraceReserveState(
        intrinsic_width=intrinsic_width,
        leading_accidental_reserve=leading_accidental_reserve,
        dotted_hook_positions=frozenset(dotted_hook_reserve_positions),
        dsb_anchor_positions=frozenset(dsb_anchor_reserve_positions),
    )


def _build_grace_timeline_state(
    request: SyllabicRowRequest,
    profile_state: SyllabicProfileState,
    reserve_state: SyllabicGraceReserveState,
) -> SyllabicGraceState | None:
    """Lay grace notes onto the row timeline using the reserve state.

    Walks the row with the intrinsic cursor, applying compound-meter and dotted
    closer adjustments plus every reserve position from the reserve state; returns
    None when the row has no positive intrinsic width (nothing to place)."""
    row = request.row
    intrinsic_width = reserve_state.intrinsic_width
    if intrinsic_width <= 0:
        return None
    raw_graces = {
        i: request.grace_raw_by_host.get(item.event.index, "")
        for i, item in enumerate(row[:-1])
        if item.event.index in request.grace_host_indices
    }
    widths = {i: 7.0 * sum(ch in "1234567" for ch in raw) for i, raw in raw_graces.items()}
    onsets = row_event_onsets(row)
    compound_beat = Fraction(3, 2)
    expiry = {
        i: (onsets[i] // compound_beat + 1) * compound_beat
        for i in widths
        if profile_state.uses_compound_meter and "~" in row[i].event.code
    }
    verse_count = max(map(len, row_lyric_profiles(row, request.lyric_text_by_event)), default=0)
    replacements = _grace_replacements(row, raw_graces, verse_count)
    connectors = _fixed_lyric_connector_positions(row, request.lyric_text_by_event)
    if profile_state.uses_compound_meter and len(row) - 2 in connectors:
        if len(connectors) == 1 and not profile_state.compound_tied_dotted_closers:
            intrinsic_width += 9.0
        else:
            connectors = frozenset()
    return SyllabicGraceState(
        intrinsic_width=intrinsic_width,
        leading_accidental_reserve=reserve_state.leading_accidental_reserve,
        dotted_hook_positions=reserve_state.dotted_hook_positions,
        dsb_anchor_positions=reserve_state.dsb_anchor_positions,
        fixed_lyric_connector_positions=connectors,
        width_by_position=widths,
        expiry_by_position=expiry,
        replacement_by_position=replacements,
        rhythmic_onsets=onsets,
        fixed_width=sum(widths.values()),
        row_lyric_verse_count=verse_count,
    )


def _grace_replacements(
    row: list[LayoutEvent], raw_graces: dict[int, str], verse_count: int
) -> dict[int, int]:
    """Match repeated graces within measures, then apply generated-tail and row-head rules."""
    if not raw_graces:
        return {}
    bars = row_barline_indices(row)

    def next_bar(position: int) -> int | None:
        index = bisect_right(bars, position)
        return bars[index] if index < len(bars) else None

    replacements: dict[int, int] = {}
    by_measure: dict[int, list[int]] = {}
    latest: dict[tuple[int, str], int] = {}
    for pos, raw in raw_graces.items():
        measure = bisect_left(bars, pos)
        by_measure.setdefault(measure, []).append(pos)
        previous = latest.get((measure, raw))
        if previous is not None:
            end = next_bar(pos) if row[pos].event.duration_slashes else None
            replacements[previous] = pos if end is None else end
        latest[measure, raw] = pos

    first_measure = min(by_measure)
    for measure, positions in by_measure.items():
        start = bars[measure - 1] + 1 if measure else 0
        generated = (
            row[-1].event.code == "|w"
            and verse_count >= 2
            and (len(positions) >= 2 or measure == first_measure and positions[0] - start >= 3)
        )
        if len(positions) >= 3 or generated:
            closing = next_bar(positions[-1])
            if closing is not None:
                replacements.setdefault(positions[0], closing)

    if 0 in raw_graces:
        first = row[0].event
        if first.duration_dots:
            replacements.clear()
        if first.duration_dots or first.duration_slashes:
            first_bar = next_bar(0)
            if first_bar is not None:
                replacements.setdefault(0, first_bar)
    return replacements


__all__ = [
    "build_syllabic_grace_state",
    "uses_hidden_rest_led_internal_zkh_reserve_release",
]

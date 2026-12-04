"""Declarative shared-grid policy rules under a row-signature grammar.

Each rule binds one notation-visible row signature (row count, measure-duration
relation, lyric-ownership vector, profile indices and an optional extra shape
test) to a shared-grid resolution. Rules carry corpus evidence as metadata; the
grammar dimensions, not document identity, select the rule.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent

from ..rows.row_signatures import (
    shared_measure_durations_match,
    shared_row_rhythm_signature,
)

LyricTextByVoice = Mapping[int, Mapping[tuple[int, int], Sequence[str]]]
RuleRows = Sequence[Sequence[LayoutEvent]]
RowLengths = Literal["equal", "distinct"]


def _bar_slots(row: Sequence[LayoutEvent]) -> tuple[int, ...]:
    return tuple(
        index for index, item in enumerate(row) if item.event.kind == MusicTokenKind.BARLINE
    )


@dataclass(frozen=True, slots=True)
class SharedGridRule:
    """One signature -> grid-resolution binding with corpus evidence refs."""

    name: str
    n_rows: int
    durations_match: bool = False
    nonempty_rows: bool = False
    visible_lyric_vector: tuple[bool, ...] | None = None
    visible_lyric_rows: tuple[bool, ...] | None = None
    visible_lyric_profile_indices: tuple[int, ...] | None = None
    row_lengths: RowLengths | None = None
    bar_slots_aligned: bool = False
    min_barlines: int | None = None
    no_leading_barline: bool = False
    all_end_with_barline: bool = False
    extra: Callable[[RuleRows], bool] | None = None
    evidence: tuple[str, ...] = ()


def _first_event_is_dotted(rows: RuleRows) -> bool:
    return "." in rows[0][0].event.code


def _parallel_voice_denominator_shape(rows: RuleRows) -> bool:
    return len({len(row) for row in rows}) > 1 and shared_row_rhythm_signature(
        rows[0]
    ) == shared_row_rhythm_signature(rows[2])


_NOTE_LIKE = {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}


def _dual_lyric_unequal_slot_shape(rows: RuleRows) -> bool:
    """Terminal/opener mark shapes that make a dual-lyric pair share one grid."""
    uses_leading_rest = (
        rows[0][0].event.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}
        and rows[1][0].event.kind in _NOTE_LIKE
    )
    uses_dual_parenthesized_openers = all(
        row[0].event.kind in _NOTE_LIKE and "(" in row[0].event.code for row in rows
    )
    uses_two_slash_terminal_closer = (
        rows[1][-2].event.kind in _NOTE_LIKE
        and ")" in rows[1][-2].event.code
        and rows[1][-2].event.duration_slashes == 2
    )
    uses_matching_opener_terminal = (
        rows[0][0].event.code == rows[1][0].event.code and uses_two_slash_terminal_closer
    )
    uses_rest_owned_terminal = (
        all(
            row[0].event.kind == MusicTokenKind.REST and row[0].event.code == "0"
            for row in rows
        )
        and sum(row[-2].event.kind == MusicTokenKind.REST for row in rows) == 1
    )
    uses_parenthesized_opener_rest_tail = (
        rows[0][0].event.kind in _NOTE_LIKE
        and "(" in rows[0][0].event.code
        and rows[1][0].event.kind == MusicTokenKind.REST
        and rows[1][-2].event.kind == MusicTokenKind.REST
    )
    return (
        ((uses_leading_rest or uses_dual_parenthesized_openers) and uses_two_slash_terminal_closer)
        or uses_matching_opener_terminal
        or uses_rest_owned_terminal
        or (
            uses_parenthesized_opener_rest_tail
            and rows[0][-2].event.kind in _NOTE_LIKE
        )
    )


def _single_lyric_unequal_slot_shape(rows: RuleRows) -> bool:
    """Slash-opener rest tails or dotted-paren closers on a single-lyric pair."""
    uses_slash_started_rest_tail = all(
        row[0].event.kind in _NOTE_LIKE and row[0].event.duration_slashes == 1
        for row in rows
    ) and all(
        row[-2].event.kind in {MusicTokenKind.REST, MusicTokenKind.EXTENSION}
        and row[-2].event.code == "-"
        for row in rows
    )
    uses_matching_dotted_closers = (
        rows[0][0].event.code == rows[1][0].event.code
        and all(
            row[-2].event.kind in _NOTE_LIKE
            and "." in row[-2].event.code
            and ")" in row[-2].event.code
            for row in rows
        )
    )
    return uses_slash_started_rest_tail or uses_matching_dotted_closers


SHARED_GRID_RULES: tuple[SharedGridRule, ...] = (
    SharedGridRule(
        name="three_voice_interleaved_lyric",
        n_rows=3,
        durations_match=True,
        nonempty_rows=True,
        visible_lyric_vector=(True, False, True),
        evidence=("event-keyed union grid; outside rows own visible lyrics",),
    ),
    SharedGridRule(
        name="three_voice_dotted_primary_lyric",
        n_rows=3,
        durations_match=True,
        nonempty_rows=True,
        visible_lyric_vector=(True, True, False),
        extra=_first_event_is_dotted,
        evidence=("dotted primary row owns the measured three-row grid",),
    ),
    SharedGridRule(
        name="primary_parallel_voice_denominator",
        n_rows=4,
        durations_match=True,
        visible_lyric_profile_indices=(0, 1),
        extra=_parallel_voice_denominator_shape,
        evidence=("unit fixture only; zero corpus firings in census 2026-12-04",),
    ),
    SharedGridRule(
        name="single_lyric_compound",
        n_rows=2,
        visible_lyric_rows=(True, False),
        row_lengths="equal",
        bar_slots_aligned=True,
        min_barlines=2,
        evidence=("highest corpus firing (census 2026-12-04): aligned bar slots",),
    ),
    SharedGridRule(
        name="lyric_unequal_slot_duration",
        n_rows=2,
        visible_lyric_rows=(True, True),
        extra=_dual_lyric_unequal_slot_shape,
        evidence=("second-highest corpus firing; terminal/opener mark shapes",),
    ),
    SharedGridRule(
        name="single_lyric_unequal_slot_duration",
        n_rows=2,
        visible_lyric_rows=(True, False),
        row_lengths="distinct",
        durations_match=True,
        all_end_with_barline=True,
        extra=_single_lyric_unequal_slot_shape,
        evidence=("slash-rest-tail or dotted-paren closer pairs (census 2026-12-04)",),
    ),
    SharedGridRule(
        name="alternating_four_voice_lyric",
        n_rows=4,
        visible_lyric_rows=(True, False, True, False),
        row_lengths="equal",
        durations_match=True,
        bar_slots_aligned=True,
        min_barlines=8,
        no_leading_barline=True,
        evidence=("four-row alternating lyric grids share one slot pattern",),
    ),
)


_RULE_BY_NAME = {rule.name: rule for rule in SHARED_GRID_RULES}


def shared_grid_rule_matches(
    name: str,
    rows: RuleRows,
    *,
    lyric_text_by_voice: LyricTextByVoice | None = None,
    visible_lyric_rows: Sequence[bool] | None = None,
    visible_lyric_profile_indices: Sequence[int] | None = None,
) -> bool:
    """Resolve one rule against the row signature; False when no dimension hits."""
    rule = _RULE_BY_NAME[name]
    if len(rows) != rule.n_rows:
        return False
    if rule.nonempty_rows and any(not row for row in rows):
        return False
    if rule.row_lengths is not None:
        equal_lengths = len({len(row) for row in rows}) == 1
        if equal_lengths != (rule.row_lengths == "equal"):
            return False
    if rule.durations_match and not shared_measure_durations_match(rows):
        return False
    if rule.bar_slots_aligned and len({tuple(_bar_slots(row)) for row in rows}) != 1:
        return False
    if rule.min_barlines is not None:
        if min(len(_bar_slots(row)) for row in rows) < rule.min_barlines:
            return False
    if rule.no_leading_barline and any(
        row[0].event.kind == MusicTokenKind.BARLINE for row in rows
    ):
        return False
    if rule.all_end_with_barline and any(
        not row or row[-1].event.kind != MusicTokenKind.BARLINE for row in rows
    ):
        return False
    if rule.visible_lyric_rows is not None and tuple(visible_lyric_rows or ()) != (
        rule.visible_lyric_rows
    ):
        return False
    if rule.visible_lyric_vector is not None:
        text_map = lyric_text_by_voice or {}
        vector = tuple(
            any(
                bool(text)
                for texts in text_map.get(row[0].voice, {}).values()
                for text in texts
            )
            for row in rows
        )
        if vector != rule.visible_lyric_vector:
            return False
    if (
        rule.visible_lyric_profile_indices is not None
        and tuple(visible_lyric_profile_indices or ())
        != rule.visible_lyric_profile_indices
    ):
        return False
    return True if rule.extra is None else rule.extra(rows)


__all__ = ["SHARED_GRID_RULES", "SharedGridRule", "shared_grid_rule_matches"]

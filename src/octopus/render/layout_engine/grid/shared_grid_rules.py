"""Declarative shared-grid policy rules under a row-signature grammar.

Each rule binds one notation-visible row signature (row count, measure-duration
relation, lyric-ownership vector, profile indices and an optional extra shape
test) to a shared-grid resolution. Rules carry corpus evidence as metadata; the
grammar dimensions, not document identity, select the rule.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from octopus.render.core.layout_types import LayoutEvent

from ..rows.row_signatures import (
    shared_measure_durations_match,
    shared_row_rhythm_signature,
)

LyricTextByVoice = Mapping[int, Mapping[tuple[int, int], Sequence[str]]]
RuleRows = Sequence[Sequence[LayoutEvent]]


@dataclass(frozen=True, slots=True)
class SharedGridRule:
    """One signature -> grid-resolution binding with corpus evidence refs."""

    name: str
    n_rows: int
    durations_match: bool = False
    nonempty_rows: bool = False
    visible_lyric_vector: tuple[bool, ...] | None = None
    visible_lyric_profile_indices: tuple[int, ...] | None = None
    extra: Callable[[RuleRows], bool] | None = None
    evidence: tuple[str, ...] = ()


def _first_event_is_dotted(rows: RuleRows) -> bool:
    return "." in rows[0][0].event.code


def _parallel_voice_denominator_shape(rows: RuleRows) -> bool:
    return len({len(row) for row in rows}) > 1 and shared_row_rhythm_signature(
        rows[0]
    ) == shared_row_rhythm_signature(rows[2])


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
)


_RULE_BY_NAME = {rule.name: rule for rule in SHARED_GRID_RULES}


def shared_grid_rule_matches(
    name: str,
    rows: RuleRows,
    *,
    lyric_text_by_voice: LyricTextByVoice | None = None,
    visible_lyric_profile_indices: Sequence[int] | None = None,
) -> bool:
    """Resolve one rule against the row signature; False when no dimension hits."""
    rule = _RULE_BY_NAME[name]
    if len(rows) != rule.n_rows:
        return False
    if rule.nonempty_rows and any(not row for row in rows):
        return False
    if rule.durations_match and not shared_measure_durations_match(rows):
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

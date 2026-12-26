"""Typed contracts for ordered syllabic-row planning and projection."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...core.layout_types import LayoutEvent, PageMetrics
from ..profiles import LegacyIntrinsicProfile


@dataclass(frozen=True, slots=True)
class SyllabicRowRequest:
    row: list[LayoutEvent]
    metrics: PageMetrics
    left: float
    right: float
    lyric_text_by_event: dict[tuple[int, int], tuple[str, ...]]
    requested_scale: float | None
    ragged: bool
    grace_host_indices: frozenset[int]
    grace_raw_by_host: dict[int, str]
    reserves_lyric_dotted_notes: bool = False
    uses_numbered_cjk_verse_label: bool = False
    intrinsic_width_adjustment: float = 0.0
    uses_lyricless_cross_row_cursor: bool = False
    terminal_cross_row_hook: bool = False
    localizes_cross_row_hook_opener: bool = False
    uses_lyricless_cross_row_compound_grid: bool = False
    uses_undivided_cross_row_hook_transfer: bool = False
    bz_spill_placeholder_positions: frozenset[int] = frozenset()
    shared_voices: bool = False


@dataclass(frozen=True, slots=True)
class SyllabicProfileState:
    profile: LegacyIntrinsicProfile
    intrinsic_width: float
    uses_compound_meter: bool
    compound_tied_dotted_closers: tuple[int, ...]
    uses_compound_half_beat_spanning_hook: bool
    uses_leading_hook_dsb_tail_grid: bool


@dataclass(frozen=True, slots=True)
class SyllabicGraceState:
    intrinsic_width: float
    leading_accidental_reserve: float
    dotted_hook_positions: frozenset[int]
    dsb_anchor_positions: frozenset[int]
    fixed_lyric_connector_positions: frozenset[int]
    width_by_position: dict[int, float]
    released_widths: tuple[float, ...]
    active_widths: tuple[float, ...]
    fixed_width: float


@dataclass(frozen=True, slots=True)
class SyllabicProjectionPlan:
    request: SyllabicRowRequest
    profile: LegacyIntrinsicProfile
    grace: SyllabicGraceState
    distributed_width: float
    leading_width: float
    scale: float
    iterative: bool
    bz_overlay_positions: frozenset[int]
    lyrics: tuple[Sequence[str], ...]
    borrowed_positions: frozenset[int]
    compact_terminal: bool
    dotted_tail: bool


__all__ = [
    "SyllabicGraceState",
    "SyllabicProfileState",
    "SyllabicProjectionPlan",
    "SyllabicRowRequest",
]

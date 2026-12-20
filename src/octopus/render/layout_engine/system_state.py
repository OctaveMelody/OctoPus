"""Shared mutable state and existing reserves for system layout passes."""

from __future__ import annotations

from dataclasses import dataclass, field

from octopus.normalization.types import MusicEvent, SystemModel
from octopus.render.core.layout_types import PageMetrics
from octopus.render.layout_engine.spacing.system_spacing import (
    DSB_INCOMING_CLEARANCE as _SYSTEM_DSB_INCOMING_CLEARANCE,
)

REPEAT_ENDING_CLEARANCE = 12.0


TERMINAL_MARK_CLEARANCE = 12.0


DSB_INCOMING_CLEARANCE = _SYSTEM_DSB_INCOMING_CLEARANCE


DSB_BRACKET_OVERLAP = 4.0


BZ_PLACEHOLDER_INDEX_START = -100000


DSB_PLACEHOLDER_INDEX_START = -150000


DSB_GENERATED_TAIL_PLACEHOLDER_INDEX_START = -300000


SHARED_DSB_PLACEHOLDER_RESERVE = 45.0


@dataclass
class _SourceRow:
    events: list[MusicEvent]
    chunks: list[list[MusicEvent]]

    @property
    def line(self) -> int:
        return self.events[0].span.start.line


@dataclass
class _SystemLayoutState:
    system: SystemModel
    metrics: PageMetrics
    page_index: int
    page_uses_legacy_intrinsic_grid: bool
    current_y: float
    max_voice_y: float
    voice_spacing: float
    system_rows: int
    system_line_start: int
    system_tail_height: float
    right: float
    system_note_start_x: float
    rows_by_voice: dict[int, list[_SourceRow]]
    bz_lines: frozenset[int]
    visible_events_by_voice: dict[int, list[MusicEvent]]
    source_line_offsets: dict[int, int]
    source_line_y_offsets: dict[int, float]
    shared_lyric_text_by_voice: dict[int, dict[tuple[int, int], tuple[str, ...]]] = field(
        default_factory=dict
    )
    shared_lyric_gap_by_voice: dict[int, dict[tuple[int, int], int]] = field(default_factory=dict)
    shared_grace_raw_by_voice: dict[int, dict[int, str]] = field(default_factory=dict)

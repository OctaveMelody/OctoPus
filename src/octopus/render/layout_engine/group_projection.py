"""Project authoritative voice groups and aligned lyricless row runs."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

from octopus.normalization.types import VoiceGroupModel
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_types import LayoutEvent, PageMetrics
from octopus.render.layout_engine.grid.beat_grid import TIMED_KINDS
from octopus.render.layout_engine.shared_system.models import SharedSystemRequest
from octopus.render.layout_engine.shared_system.pipeline import (
    SharedSystemPipelineRequest,
    run_shared_system_pipeline,
)
from octopus.render.layout_engine.shared_system.projection import SharedProjectionPlan


def _is_direct_grid_candidate(events: list[LayoutEvent]) -> bool:
    """Four-voice groups can project independently, including decorated or lyricless rows."""
    if len({item.voice for item in events}) != 4:
        return False
    allowed = {
        MusicTokenKind.BARLINE,
        *TIMED_KINDS,
        MusicTokenKind.SPAN_START,
        MusicTokenKind.SPAN_END,
        MusicTokenKind.ANNOTATION,
        MusicTokenKind.GRACE_GROUP,
    }
    return not any(item.event.kind not in allowed for item in events)


def project_voice_groups(
    system: SharedSystemRequest,
    metrics: PageMetrics,
    groups: tuple[VoiceGroupModel, ...],
    verse_count: int,
    protect_lyrics: bool,
) -> dict[tuple[int, int], SharedProjectionPlan]:
    """Project independent groups before trying a whole system and then aligned runs."""
    plans: dict[tuple[int, int], SharedProjectionPlan] = {}

    first: SharedProjectionPlan | None = None

    def project(request: SharedSystemRequest, verses: int) -> None:
        nonlocal first
        plan = run_shared_system_pipeline(SharedSystemPipelineRequest(request, metrics, verses))
        first = first or plan
        _register_shared_projection_plan(plans, plan)

    for group in groups:
        if len(group.rows) < 2:
            continue
        lines = set(group.source_lines)
        members = [i for i in system.events if i.event.span.start.line in lines]
        if not _is_direct_grid_candidate(members):
            continue
        voices = {i.voice for i in members}
        lyrics, gaps = system.lyric_text_by_voice, system.lyric_gap_by_voice
        request = replace(
            system, events=members, system_row_count=len(group.rows),
            authoritative_group_index=group.index,
            lyric_text_by_voice={v: lyrics[v] for v in lyrics if v in voices},
            lyric_gap_by_voice={v: gaps[v] for v in gaps if v in voices},
            hidden_events=tuple(
                i for i in system.hidden_events
                if i.voice in voices and i.event.span.start.line in lines
            ),
        )
        project(request, verse_count)
    if first is None:
        project(system, verse_count)
    else:
        # Preserve the first accepted plan when explicitly supplied groups overlap.
        _register_shared_projection_plan(plans, first)
    for run in _aligned_runs(system, protect_lyrics):
        run_voices = dict.fromkeys(row[0].voice for row in run)
        if len(run) < 2 or len(run_voices) != len(run):
            continue
        # Keep the system-wide lyric widths for stacked verses assigned to a different voice.
        project(SharedSystemRequest(
            events=[item for row in run for item in row], left=system.left,
            lyric_text_by_voice={v: {} for v in run_voices},
            lyric_gap_by_voice={v: {} for v in run_voices},
            grace_raw_by_voice={}, system_row_count=None,
            grid_lyric_text_by_voice=system.grid_lyric_text_by_voice,
        ), 0)
    return plans


def _aligned_runs(
    system: SharedSystemRequest, protect_lyrics: bool,
) -> Iterator[list[list[LayoutEvent]]]:
    rows: dict[int, list[LayoutEvent]] = {}
    for item in system.events:
        rows.setdefault(item.line, []).append(item)
    if len({row[0].voice for row in rows.values()}) == len(rows):
        return
    excluded = {
        v for v, text in system.lyric_text_by_voice.items()
        if protect_lyrics and any(map(any, text.values()))
    }
    run: list[list[LayoutEvent]] = []
    for line, row in sorted(rows.items()):
        eligible = row[0].x == system.left and row[0].voice not in excluded
        if run and (not eligible or line != run[-1][0].line + 1):
            yield run
            run = []
        if eligible:
            run.append(row)
    if run:
        yield run


def _register_shared_projection_plan(
    plans: dict[tuple[int, int], SharedProjectionPlan],
    plan: SharedProjectionPlan | None,
) -> None:
    if plan is None:
        return
    for row in plan.request.rows:
        if row:
            key = (row[0].voice, row[0].line)
            # A directly projected event-keyed plan owns the group's x values;
            # later lyricless/secondary passes must not replace it with a
            # legacy cursor plan.
            if plan.grid_owned or key not in plans or not plans[key].grid_owned:
                plans[key] = plan

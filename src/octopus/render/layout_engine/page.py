"""Lay out a score page and apply final endpoint and page-height adjustments."""

from __future__ import annotations

from dataclasses import replace

from octopus.normalization.types import ScoreModel
from octopus.render.core.layout_metrics import page_metrics
from octopus.render.core.layout_types import (
    LayoutEvent,
    LayoutPage,
)
from octopus.render.core.score_meter import meter_before_line, opening_meter
from octopus.render.layout_engine.constructs import (
    retarget_unresolved_endpoint_starts as _retarget_unresolved_endpoint_starts,
)
from octopus.render.layout_engine.first_tie_lift import plan_first_tie_lift_rows
from octopus.render.layout_engine.header import compute_header
from octopus.render.layout_engine.lyrics.lyric_selection import (
    is_supported_legacy_lyric_line as _is_supported_legacy_lyric_line,
)
from octopus.render.layout_engine.page_fit import fit_page_height as _fit_page_height
from octopus.render.layout_engine.spacing.vertical_spacing import (
    multi_voice_leading_clearance as _multi_voice_leading_clearance,
)
from octopus.render.layout_engine.system import _layout_system
from octopus.render.layout_engine.system_preparation import _prepare_system_layout


def layout_page(model: ScoreModel, page_index: int) -> LayoutPage:
    metrics = page_metrics(model)
    if page_index >= len(model.pages):
        return LayoutPage(
            metrics=metrics,
            page_index=page_index + 1,
            header=compute_header(model),
        )

    page_model = model.pages[page_index]
    default_meter = opening_meter(model)
    meter_by_system = {}
    first_meter = None
    for index, system in enumerate(page_model.systems, start=1):
        if system.music_line_numbers:
            meter = meter_before_line(model, system.music_line_numbers[0])
            if first_meter is None:
                first_meter = meter[1]
        elif system.source_span is not None:
            meter = meter_before_line(model, system.source_span.start.line)
        else:
            meter = default_meter
        meter_by_system[index] = meter
    page_meter = metrics.time_sig if first_meter is None else first_meter
    metrics = replace(metrics, time_sig=page_meter)
    header = compute_header(model)
    header.time_sig = page_meter
    layout = LayoutPage(
        metrics=metrics,
        page_index=page_index + 1,
        header=header,
        source_voice_by_line=dict(model.source_voice_by_line),
        unresolved_span_states=model.unresolved_span_states,
        meter_by_system=meter_by_system,
    )
    page_uses_legacy_intrinsic_grid = any(
        _is_supported_legacy_lyric_line(lyric)
        for system in page_model.systems
        for voice in system.voices if voice.voice == 0
        for lyric in voice.lyrics
    )
    current_y = float(metrics.continuation_music_start_y)
    if page_index == 0:
        current_y = float(metrics.music_start_y - (0 if header.tempo else 30))
    if page_model.systems:
        current_y += _multi_voice_leading_clearance(page_model.systems[0])

    visual_line = 1
    carry: list[LayoutEvent] = []
    for index, system in enumerate(page_model.systems, start=1):
        state = _prepare_system_layout(
            model=model, page_index=page_index, system_index=index, system=system,
            metrics=replace(metrics, time_sig=meter_by_system[index][1]),
            page_uses_legacy_intrinsic_grid=page_uses_legacy_intrinsic_grid,
            current_y=current_y, visual_line=visual_line,
        )
        carry = _layout_system(layout, state, index, carry)
        current_y = state.max_voice_y + state.system_tail_height
        if any(state.visible_events_by_voice.values()):
            visual_line += state.system_rows
    _retarget_unresolved_endpoint_starts(layout)
    _fit_page_height(layout)
    layout.first_tie_lift_rows = plan_first_tie_lift_rows(model, page_index, layout)
    return layout

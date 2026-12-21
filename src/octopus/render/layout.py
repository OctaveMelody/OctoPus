"""Stable entry points; implementations live in the focused modules below."""

from octopus.normalization.types import (
    LyricLineModel,
    MusicEvent,
    ScoreModel,
    SystemModel,
    VoiceGroupModel,
    VoiceModel,
)
from octopus.parser.ast import MusicTokenKind
from octopus.render.core.layout_metrics import (
    DEFAULT_PAGE_HEIGHT,
    DEFAULT_PAGE_WIDTH,
    page_metrics,
)
from octopus.render.core.layout_types import (
    DEFAULT_NOTE_START_OFFSET,
    LayoutAddress,
    LayoutConstruct,
    LayoutEvent,
    LayoutGrace,
    LayoutHeader,
    LayoutLyric,
    LayoutMark,
    LayoutPage,
    LayoutVoiceBrace,
    PageMetrics,
    RowLayoutInput,
)
from octopus.render.core.layout_widths import (
    BARLINE_EXTRA_GAP,
    BARLINE_WIDTH,
    EXTENSION_WIDTH,
    INLINE_TIME_SIGNATURE_WIDTH,
    MEASURE_GAP,
    NOTE_WIDTH,
    REST_WIDTH,
    compute_event_width,
)
from octopus.render.layout_engine.event_selection import visible_events_for_layout
from octopus.render.layout_engine.grid.beat_grid import TIMED_KINDS
from octopus.render.layout_engine.header import compute_header
from octopus.render.layout_engine.hidden.hidden_rest_slots import reconcile_hidden_rest_slots
from octopus.render.layout_engine.hidden.hidden_stream_layout import (
    hidden_dsb_events_for_layout,
    lower_aligned_visible_dsb_targets,
)
from octopus.render.layout_engine.hidden.hidden_streams import (
    BZ_PLACEHOLDER_INDEX_START,
    DSB_PLACEHOLDER_INDEX_START,
)
from octopus.render.layout_engine.page import layout_page
from octopus.render.layout_engine.parallel_sustain import align_parallel_sustain_sentinel_rows
from octopus.render.layout_engine.profiles import SystemSpacingProfile
from octopus.render.layout_engine.shared_system.hidden_projection import (
    reproject_hidden_dsb_events,
)
from octopus.render.layout_engine.shared_system.models import SharedSystemRequest
from octopus.render.layout_engine.shared_system.pipeline import (
    SharedSystemPipelineRequest,
    run_shared_system_pipeline,
)
from octopus.render.layout_engine.shared_system.projection import (
    SHARED_DSB_PLACEHOLDER_RESERVE,
    SharedProjectionPlan,
)
from octopus.render.layout_engine.spacing.system_spacing import (
    DSB_INCOMING_CLEARANCE,
    REPEAT_ENDING_CLEARANCE,
)
from octopus.render.layout_engine.spacing.vertical_spacing import (
    DSB_BRACKET_OVERLAP,
    TERMINAL_MARK_CLEARANCE,
)
from octopus.render.layout_engine.syllabic.models import SyllabicRowRequest
from octopus.render.layout_engine.syllabic.planning import build_syllabic_projection_plan
from octopus.render.layout_engine.syllabic.projection import project_syllabic_row
from octopus.render.layout_engine.system_state import DSB_GENERATED_TAIL_PLACEHOLDER_INDEX_START

__all__ = [
    "BARLINE_EXTRA_GAP",
    "BARLINE_WIDTH",
    "BZ_PLACEHOLDER_INDEX_START",
    "DEFAULT_NOTE_START_OFFSET",
    "DEFAULT_PAGE_HEIGHT",
    "DEFAULT_PAGE_WIDTH",
    "DSB_BRACKET_OVERLAP",
    "DSB_GENERATED_TAIL_PLACEHOLDER_INDEX_START",
    "DSB_INCOMING_CLEARANCE",
    "DSB_PLACEHOLDER_INDEX_START",
    "EXTENSION_WIDTH",
    "INLINE_TIME_SIGNATURE_WIDTH",
    "LayoutAddress",
    "LayoutConstruct",
    "LayoutEvent",
    "LayoutGrace",
    "LayoutHeader",
    "LayoutLyric",
    "LayoutMark",
    "LayoutPage",
    "LayoutVoiceBrace",
    "LyricLineModel",
    "MEASURE_GAP",
    "MusicEvent",
    "MusicTokenKind",
    "NOTE_WIDTH",
    "PageMetrics",
    "REPEAT_ENDING_CLEARANCE",
    "REST_WIDTH",
    "RowLayoutInput",
    "SHARED_DSB_PLACEHOLDER_RESERVE",
    "ScoreModel",
    "SharedProjectionPlan",
    "SharedSystemPipelineRequest",
    "SharedSystemRequest",
    "SyllabicRowRequest",
    "SystemModel",
    "SystemSpacingProfile",
    "TERMINAL_MARK_CLEARANCE",
    "TIMED_KINDS",
    "VoiceGroupModel",
    "VoiceModel",
    "align_parallel_sustain_sentinel_rows",
    "build_syllabic_projection_plan",
    "compute_event_width",
    "compute_header",
    "hidden_dsb_events_for_layout",
    "layout_page",
    "lower_aligned_visible_dsb_targets",
    "page_metrics",
    "project_syllabic_row",
    "reconcile_hidden_rest_slots",
    "reproject_hidden_dsb_events",
    "run_shared_system_pipeline",
    "visible_events_for_layout",
]

"""Stable entry points; implementations live in the focused modules below."""

from octopus.normalization.types import MusicEvent as MusicEvent
from octopus.parser.ast import MusicTokenKind as MusicTokenKind

from ..beat_grid_engine.analysis import (
    analyze_line,
    analyze_line_with_lyric_text,
    four_voice_majority_beat_shape,
)
from ..beat_grid_engine.lyrics import (
    is_cjk,
    lyric_overflow,
    lyric_units,
    syllable_overflows,
    syllable_texts,
)
from ..beat_grid_engine.natural import (
    compression_scale,
    natural_layout,
    natural_measure_widths,
    natural_measure_widths_for_lines,
)
from ..beat_grid_engine.projection import project_event_keyed_grid, project_shared_grid
from ..beat_grid_engine.spacing import (
    beat_barline_trailing,
    beat_terminal,
    duration_beats,
    duration_fraction,
    is_note,
    leading_width,
    target_spacing,
    within_beat_spacing,
    within_beat_trailing,
)
from ..beat_grid_engine.types import (
    BARLINE_GAP,
    FINAL_SYMBOL_WIDTH,
    PLAIN_NOTE_STEP,
    UNDERLINED_NOTE_STEP,
    Beat,
    BeatGridLayout,
    BeatItem,
    BeatShape,
    GridEventKey,
    Line,
    Measure,
    SharedGridProjection,
    SharedGridRow,
)
from ..beat_grid_engine.types import METER_LABEL_WIDTH as METER_LABEL_WIDTH
from ..beat_grid_engine.types import PUNCTUATION as PUNCTUATION
from ..beat_grid_engine.types import SYLLABLE_KINDS as SYLLABLE_KINDS
from ..beat_grid_engine.types import TIMED_KINDS as TIMED_KINDS
from ..beat_grid_engine.types import LyricTextByEvent as LyricTextByEvent

__all__ = [
    "BARLINE_GAP",
    "Beat",
    "BeatGridLayout",
    "BeatItem",
    "BeatShape",
    "FINAL_SYMBOL_WIDTH",
    "GridEventKey",
    "Line",
    "Measure",
    "PLAIN_NOTE_STEP",
    "SharedGridProjection",
    "SharedGridRow",
    "UNDERLINED_NOTE_STEP",
    "analyze_line",
    "analyze_line_with_lyric_text",
    "beat_barline_trailing",
    "beat_terminal",
    "compression_scale",
    "duration_beats",
    "duration_fraction",
    "four_voice_majority_beat_shape",
    "is_cjk",
    "is_note",
    "leading_width",
    "lyric_overflow",
    "lyric_units",
    "natural_layout",
    "natural_measure_widths",
    "natural_measure_widths_for_lines",
    "project_event_keyed_grid",
    "project_shared_grid",
    "syllable_overflows",
    "syllable_texts",
    "target_spacing",
    "within_beat_spacing",
    "within_beat_trailing",
]

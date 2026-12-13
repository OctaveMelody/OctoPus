"""Stable entry points; implementations live in the focused modules below."""

from octopus.normalization.types import MusicEvent as MusicEvent
from octopus.parser.ast import MusicTokenKind as MusicTokenKind

from ..beat_grid_engine.analysis import _analyze_line_exact as _analyze_line_exact
from ..beat_grid_engine.analysis import _repartition_exact_lines as _repartition_exact_lines
from ..beat_grid_engine.analysis import (
    analyze_line,
    analyze_line_with_lyric_text,
    four_voice_majority_beat_shape,
)
from ..beat_grid_engine.exact_spacing import (
    _accidental_column_reserve as _accidental_column_reserve,
)
from ..beat_grid_engine.exact_spacing import _annotation_widths as _annotation_widths
from ..beat_grid_engine.exact_spacing import (
    _barline_trailing_for_beat as _barline_trailing_for_beat,
)
from ..beat_grid_engine.exact_spacing import _leading_width_fraction as _leading_width_fraction
from ..beat_grid_engine.exact_spacing import (
    _phantom_column_step_fraction as _phantom_column_step_fraction,
)
from ..beat_grid_engine.exact_spacing import _target_spacing_fraction as _target_spacing_fraction
from ..beat_grid_engine.exact_spacing import (
    _trailing_or_overflow_fraction as _trailing_or_overflow_fraction,
)
from ..beat_grid_engine.exact_spacing import (
    _within_beat_spacing_fraction as _within_beat_spacing_fraction,
)
from ..beat_grid_engine.exact_spacing import (
    _within_beat_trailing_fraction as _within_beat_trailing_fraction,
)
from ..beat_grid_engine.grace import _grace_marker_shifts as _grace_marker_shifts
from ..beat_grid_engine.lyrics import _associated_overflow as _associated_overflow
from ..beat_grid_engine.lyrics import _lyric_overflow_fraction as _lyric_overflow_fraction
from ..beat_grid_engine.lyrics import (
    is_cjk,
    lyric_overflow,
    lyric_units,
    syllable_overflows,
    syllable_texts,
)
from ..beat_grid_engine.meter import _apply_meter_label_shifts as _apply_meter_label_shifts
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
from ..beat_grid_engine.types import _ExactBeat as _ExactBeat
from ..beat_grid_engine.types import _ExactGridItem as _ExactGridItem
from ..beat_grid_engine.types import _ExactLine as _ExactLine
from ..beat_grid_engine.types import _ExactMeasure as _ExactMeasure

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

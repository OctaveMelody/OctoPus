"""Shared event-width calculations used by layout and row justification."""

from __future__ import annotations

from octopus.normalization.types import MusicEvent
from octopus.parser.ast import MusicTokenKind

from .layout_types import LayoutEvent

NOTE_WIDTH = 30.0
REST_WIDTH = 20.0
BARLINE_WIDTH = 20.0
EXTENSION_WIDTH = 30.0
BARLINE_EXTRA_GAP = 8.0
MEASURE_GAP = 8.0
INLINE_TIME_SIGNATURE_WIDTH = 24.0
BZ_OVERLAY_CLEARANCE = 9.0

# The gap after a barline exists once per layout model, at that model's scale.
# All values are oracle-decoded literals; keep the decimals exactly as written
# (WIDTH_RULES U-1/U-2). Natural path: BARLINE_WIDTH + MEASURE_GAP = 28.0 px.
# Shared-system intrinsic raw units: 25.2 (0.9 of the 28.0 base) and the hook-
# extended closer 34.2. Beat-grid natural units: 35.0 (Fraction(70, 2)).
INTRINSIC_BAR_GAP = 25.2
EXTENDED_INTRINSIC_BAR_GAP = 34.2
BEAT_GRID_BARLINE_GAP = 35.0
# Intrinsic natural steps (WIDTH_RULES U-1/U-2): keep these measured decimals literal.
INTRINSIC_SHORT_STEP = 18.0
INTRINSIC_PLAIN_STEP = 27.0
INTRINSIC_LONG_STEP = 36.0


def _is_zero_space_barline(event: MusicEvent) -> bool:
    return event.kind == MusicTokenKind.BARLINE and event.code.startswith("|n")


# Natural per-event advance (rows/row_sizing) and duration-proportional weight
# (row justification, hidden streams) are two decoded models sharing one
# dispatch shape. Keep both literal tables visible: the models intentionally
# diverge for double-slashed notes (30/20 advance vs flat 15 weight) and for
# hooks and inline meters, which the proportional model ignores.
_NATURAL_NOTE_WIDTHS: dict[int, float] = {0: NOTE_WIDTH, 1: 20.0, 2: NOTE_WIDTH, 3: 20.0}
_NATURAL_DEFAULT_WIDTH = 20.0
_NATURAL_HOOK_WIDTH = 12.0
_DURATION_WEIGHT_SLASHED_ONE = 20.0
_DURATION_WEIGHT_SLASHED_TWO_PLUS = 15.0
_DOTTED_MULTIPLIER = 1.5
_HOOK_MARKS = ("zkh", "ykh")


def _barline_advance(event: MusicEvent, *, include_inline_meter: bool) -> float:
    if _is_zero_space_barline(event):
        return INLINE_TIME_SIGNATURE_WIDTH if "'p:" in event.code else 0.0
    width = BARLINE_WIDTH
    if include_inline_meter and "'p:" in event.code:
        width += INLINE_TIME_SIGNATURE_WIDTH
    return width


def _with_hook(event: MusicEvent, width: float) -> float:
    hooked = any(mark in event.decorations for mark in _HOOK_MARKS)
    return width + _NATURAL_HOOK_WIDTH if hooked else width


def compute_event_width(event: MusicEvent) -> float:
    if event.kind == MusicTokenKind.BARLINE:
        return _barline_advance(event, include_inline_meter=True)
    if event.kind == MusicTokenKind.EXTENSION:
        return _with_hook(event, EXTENSION_WIDTH)
    if event.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}:
        return _with_hook(event, REST_WIDTH)
    if event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}:
        base = _NATURAL_NOTE_WIDTHS.get(event.duration_slashes, _NATURAL_DEFAULT_WIDTH)
        if event.duration_dots > 0:
            base *= _DOTTED_MULTIPLIER
        return _with_hook(event, base)
    return NOTE_WIDTH


def event_duration_weight(event: LayoutEvent) -> float:
    """Return a proportional weight for spacing based on event duration."""
    music_event = event.event
    if music_event.kind == MusicTokenKind.BARLINE:
        return _barline_advance(music_event, include_inline_meter=False)
    if music_event.kind == MusicTokenKind.EXTENSION:
        return EXTENSION_WIDTH
    if music_event.kind in {MusicTokenKind.REST, MusicTokenKind.HIDDEN_REST}:
        return REST_WIDTH
    if music_event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}:
        slashes = music_event.duration_slashes
        base = (
            NOTE_WIDTH
            if slashes == 0
            else _DURATION_WEIGHT_SLASHED_ONE
            if slashes == 1
            else _DURATION_WEIGHT_SLASHED_TWO_PLUS
        )
        if music_event.duration_dots > 0:
            base *= _DOTTED_MULTIPLIER
        return base
    return NOTE_WIDTH

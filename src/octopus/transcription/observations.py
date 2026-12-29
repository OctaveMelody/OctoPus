"""Stable records shared by image recognition and transcription assembly."""

from __future__ import annotations

from dataclasses import dataclass, fields

from .components import Box
from .decorations import Hairpin
from .ornaments import EndingSegment, GraceGroup
from .pitch_marks import PitchMarkCandidate
from .text import TextMergeConflict, TextSpan
from .voices import DsbOverlay, VoiceGroup


@dataclass(frozen=True, slots=True)
class Note:
    digit: str
    box: Box
    confidence: float
    octave: int = 0
    duration_slashes: int = 0
    duration_dots: int = 0
    accidental: str = ""
    decorations: tuple[str, ...] = ()
    annotations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MusicRow:
    notes: tuple[Note, ...]
    barlines: tuple[int, ...]
    box: Box
    unresolved_marks: tuple[Box, ...]
    # Indices address notes only; None marks an endpoint cut at a row barline.
    slurs: tuple[tuple[int | None, int | None], ...] = ()
    graces: tuple[GraceGroup, ...] = ()
    endings: tuple[EndingSegment, ...] = ()
    parentheses: tuple[tuple[int, str], ...] = ()
    hairpins: tuple[Hairpin, ...] = ()
    decoration_regions: tuple[Box, ...] = ()
    score_directions: tuple[tuple[int, str], ...] = ()
    # Observation only (plan §6 step 1): never read by compilation or rendering.
    # Plausible octave dots the rules refused (plan §6 step 5): located losses for review, never
    # emitted marks. Empty unless a row actually rejected a mark-shaped component near a digit.
    pitch_mark_regions: tuple[Box, ...] = ()
    pitch_mark_candidates: tuple[PitchMarkCandidate, ...] = ()
    slur_origins: tuple[tuple[tuple[int | None, int | None], Box, int], ...] = ()
    # Inclusive note indices of visually corroborated numbered groups.
    tuplets: tuple[tuple[int, int], ...] = ()
    # A breath can follow a sustain dash, which has no Note record.
    sustain_breaths: tuple[Box, ...] = ()

    def __setstate__(self, state: list[object]) -> None:
        # Earlier frozen, slotted observations end at tuplets.
        schema = fields(self)
        if len(state) == len(schema) - 1:
            state = [*state, ()]
        for field, value in zip(schema, state, strict=True):
            object.__setattr__(self, field.name, value)


@dataclass(frozen=True, slots=True)
class BzOverlay:
    anchor: int
    row: MusicRow


@dataclass(frozen=True, slots=True)
class PageObservation:
    width: int
    height: int
    rows: tuple[MusicRow, ...]
    candidate_digits: int
    text_spans: tuple[TextSpan, ...] = ()
    text_source: str = "unavailable"
    voice_groups: tuple[VoiceGroup, ...] = ()
    dsb_overlays: tuple[DsbOverlay, ...] = ()
    bz_overlays: tuple[BzOverlay, ...] = ()
    unresolved_braces: tuple[Box, ...] = ()
    excluded_regions: tuple[Box, ...] = ()
    native_text_spans: tuple[TextSpan, ...] | None = None
    ocr_text_spans: tuple[TextSpan, ...] | None = None
    text_merge_conflicts: tuple[TextMergeConflict, ...] = ()
    non_lyric_regions: tuple[Box, ...] = ()
    # Single lyric characters that a focused re-read added to text_spans. They are already in
    # text_spans; this records them separately so compilation can report each one for review.
    recovered_lyric_glyphs: tuple[TextSpan, ...] = ()

"""Select system lyric widths and aligned lyricless voice authorities."""

from __future__ import annotations

from itertools import pairwise

from octopus.normalization.types import LyricLineModel, SystemModel
from octopus.render.core.layout_types import LayoutEvent, LayoutPage, PageMetrics

from .grid.grid_policies import uses_parallel_first_ending_bilingual_grid
from .lyrics.lyric_selection import is_supported_legacy_lyric_line
from .lyrics.lyrics import _legacy_lyric_text_by_event, _single_voice_owner_by_line
from .rows.row_signatures import shared_row_rhythm_signature
from .shared_measure.slicing import row_barline_indices
from .shared_system.parallel_refrain import uses_parallel_refrain_rows
from .streams import uses_compound_meter
from .system_state import _SystemLayoutState


def _include_aligned_lyricless_voice_authorities(
    metrics: PageMetrics,
    state: _SystemLayoutState,
    rows: list[list[LayoutEvent]],
    ascii_dual: bool,
) -> None:
    visible = state.visible_events_by_voice
    texts = state.shared_lyric_text_by_voice
    if not texts:
        return
    left = state.system_note_start_x
    # Counts are frozen. Newly aligned rows can still match later voices.
    counts = {len(visible[i]) for i in texts}
    rhythms = [shared_row_rhythm_signature(row) for row in rows]
    distinct = len(set(rhythms)) == len(rows)
    slots = [(len(row), row_barline_indices(row)) for row in rows]
    mixed = any(item.x != left for row in rows for item in row if item.slot == 0)
    compact = len(rows) == 4 and left == 83.0
    for i, row in enumerate(rows):
        if i in texts or not visible[i] or not row or row[0].x != left:
            continue
        aligned = mixed or compact or len(visible[i]) not in counts
        same_rhythm = any(rhythms[i] == rhythms[j] for j in texts)
        if len(rows) >= 3:
            aligned |= same_rhythm or (distinct and any(slots[i] == slots[j] for j in texts))
        elif len(rows) == 2 and len(texts) == 1:
            aligned |= (
                ascii_dual
                or same_rhythm
                and (
                    uses_compound_meter(metrics.time_sig)
                    or any(
                        "(" in a.code and ")" in b.code and text.startswith("\u3000")
                        for j, lyrics in texts.items()
                        for a, b in pairwise(visible[j])
                        for text in lyrics.get((a.span.start.line, a.index), ())
                    )
                )
            )
        if aligned:
            texts[i] = {}
            state.shared_lyric_gap_by_voice[i] = {}


def _collect_system_lyric_authorities(
    system: SystemModel,
    metrics: PageMetrics,
    layout: LayoutPage,
    state: _SystemLayoutState,
    events: list[LayoutEvent],
    associations: dict[int, list[LyricLineModel]],
) -> tuple[dict[int, dict[tuple[int, int], tuple[str, ...]]], int, bool]:
    rows: list[list[LayoutEvent]] = [[] for _ in system.voices]
    by_line: dict[int, list[LayoutEvent]] = {}
    for item in events:
        rows[item.voice].append(item)
        by_line.setdefault(item.event.span.start.line, []).append(item)
    owners = _single_voice_owner_by_line(system)
    voice_for_line = {
        line: i for i, voice in enumerate(system.voices) for line in voice.music_line_numbers
    }
    verses = max(map(len, associations.values()), default=0)
    bilingual = uses_parallel_first_ending_bilingual_grid(
        rows,
        tuple(
            len(associations.get(row[0].event.span.start.line, ())) if row else 0 for row in rows
        ),
    )
    left = state.system_note_start_x
    shared = (
        bilingual
        or any(item.x < left for item in events)
        or (verses >= 2 and uses_parallel_refrain_rows(rows))
    )
    texts = state.shared_lyric_text_by_voice
    gaps = state.shared_lyric_gap_by_voice
    if bilingual:
        # Only the first pair determines widths. Both pairs still render.
        texts.clear()
        gaps.clear()
    grid: dict[int, dict[tuple[int, int], tuple[str, ...]]] = {}
    for line, lyrics in associations.items():
        association = {line: lyrics}
        owner = voice_for_line.get(line)
        if owner is not None:
            grid_text = _legacy_lyric_text_by_event(
                metrics,
                layout.header,
                rows[owner],
                association,
                append_floating_punctuation=False,
                source_voice_owner_by_line=owners,
            )
            if grid_text:
                grid.setdefault(owner, {}).update(grid_text)
        if not shared or (bilingual and line != rows[0][0].event.span.start.line):
            continue
        source = by_line.get(line)
        active = [lyric for lyric in lyrics if lyric.tokens]
        if (
            not source
            or source[0].x != left
            or not active
            or not all(map(is_supported_legacy_lyric_line, active))
        ):
            continue
        i = source[0].voice
        line_gaps: dict[tuple[int, int], int] = {}
        line_text = _legacy_lyric_text_by_event(
            metrics,
            layout.header,
            source,
            association,
            source_voice_owner_by_line=owners,
            gaps=line_gaps,
        )
        texts.setdefault(i, {}).update(line_text)
        gaps.setdefault(i, {}).update(line_gaps)
    ascii_dual = (
        verses >= 2
        and any("&dsb_a" in item.event.code for item in events)
        and all(
            c.isascii() or c.isspace()
            for voice in texts.values()
            for words in voice.values()
            for word in words
            for c in word
        )
    )
    _include_aligned_lyricless_voice_authorities(metrics, state, rows, ascii_dual)
    return grid, verses, ascii_dual

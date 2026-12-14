"""Admission rules for a temporary voice ending at the last visible barline."""

from __future__ import annotations

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..grid.beat_grid import TIMED_KINDS
from ..shared_measure.slicing import row_barline_indices
from .dsb_shadow_grid import _blocks, _project
from .models import DsbShadowGridProjection, LyricTextByVoice


def build_trailing_dsb_shadow_grid(
    rows: list[list[LayoutEvent]],
    hidden_events: tuple[LayoutEvent, ...],
    *,
    left: float,
    lyric_text_by_voice: LyricTextByVoice,
) -> DsbShadowGridProjection | None:
    if len(rows) != 4 or any(not row or row[0].x != left for row in rows):
        return None
    result = _blocks(rows, hidden_events, trailing=True)
    if result is None:
        return None
    blocks, final = result
    block = blocks[0]
    if final != 7 or block.bars not in (2, 6) or block.start + block.bars != final:
        return None
    allowed = {MusicTokenKind.BARLINE, *TIMED_KINDS}
    if any(i.event.kind not in allowed for row in (*rows, block.hidden) for i in row):
        return None
    if any(
        block.row[index].block != "dsb-tail"
        for index in row_barline_indices(block.row)[block.start + 1 :]
    ):
        return None
    source_lines = {item.event.span.start.line for row in rows for item in row}
    filtered = {
        row[0].voice: {
            key: texts
            for key, texts in lyric_text_by_voice.get(row[0].voice, {}).items()
            if key[0] in source_lines
        }
        for row in rows
    }
    if block.bars == 2:
        if len({(len(row), tuple(row_barline_indices(row))) for row in rows}) != 1:
            return None
        for index, row in enumerate(rows):
            verses = filtered[row[0].voice].values()
            owns_lyrics = any(text for texts in verses for text in texts)
            if owns_lyrics != (index in (0, 2)):
                return None
            if owns_lyrics and any(len(texts) != 2 for texts in verses):
                return None
    else:
        anchor = block.row[block.anchor_index]
        if (
            block.row is not rows[2]
            or block.hidden[0].event.span.start.offset <= anchor.event.span.start.offset
        ):
            return None
    return _project(rows, blocks, final, filtered, trailing=True)


__all__ = ["build_trailing_dsb_shadow_grid"]

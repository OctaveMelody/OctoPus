"""Shared classification of wide (CJK/full-width) glyphs in lyric and name text."""

from __future__ import annotations

import unicodedata

# Full-width clause marks trimmed from lyric ends when measuring clearance.
CJK_TRAILING_PUNCTUATION = "，。！？、；："


def is_wide(character: str) -> bool:
    return unicodedata.east_asian_width(character) in {"W", "F"}


def has_single_cjk_lyric_anchor(texts: tuple[str, ...]) -> bool:
    return any(texts) and all(len(text) == 1 and is_wide(text) for text in texts if text)


def wide_count(text: str, *, ignore_space: bool = False) -> int:
    return sum(is_wide(c) for c in text if not ignore_space or not c.isspace())


def display_cells(text: str) -> int:
    """Monospace cells consumed by the text: two per wide glyph, one otherwise."""
    return len(text) + wide_count(text)

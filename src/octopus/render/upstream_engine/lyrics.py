"""Upstream lyric model (Tier B M2-4a): the slot-token law and melisma counts.

Law source: ``jianpu-spec/bin/jps2svg.py`` — ``LyricLine.parse`` :660-726,
``is_punct`` :214-215, and the slot table of ``Renderer._render_system``
:1717-1757.  A lyric row is a sequence of *slots*, one per note position:
``@`` skips a slot, one token holds everything sung on one note, ``~`` welds the
next character onto the current slot, ``-``/``/`` extend without a new slot, an
English word is one slot, and punctuation attaches to the slot before it.

The IR keeps its own lyric token kinds (which glue a trailing ``-`` to a word and
keep punctuation separate), so this transcribes the upstream law over the row's
raw body instead of re-kinding IR tokens.  ``Item.order`` from :mod:`.systems`
supplies the source-order clustering the law needs.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

from octopus.render.upstream_engine.systems import Item, classify_rows

Slot = str | None  # None is upstream's '@': a skipped note position


def is_punct(char: str) -> bool:
    """Upstream :214-215 — any Unicode punctuation codepoint."""
    return unicodedata.category(char).startswith("P")


@dataclass(frozen=True, slots=True)
class LyricLine:
    """One lyric row: its slot tokens plus the two marks drawn beside them."""

    voice: int = 1
    raw: str = ""
    source_line: int | None = None
    slots: tuple[Slot, ...] = ()
    annotation: str = ""
    brace_at: int = -1
    brace_close: int = -1


def parse_lyric(raw: str, *, voice: int = 1, source_line: int | None = None) -> LyricLine:
    """Upstream ``LyricLine.parse`` over the body of a ``C`` line."""
    text = raw
    index, length = 0, len(text)
    slots: list[Slot] = []
    annotation = ""
    brace_at = -1
    brace_close = -1

    while index < length and text[index] in " \t@":
        if text[index] == "@":
            slots.append(None)
        index += 1
    if index < length and text[index] == '"':
        end = text.find('"', index + 1)
        end = length if end < 0 else end
        annotation = text[index + 1 : end].replace("_", " ")
        index = end + 1

    while index < length:
        char = text[index]
        if char in " \t":
            index += 1
        elif char == '"':
            end = text.find('"', index + 1)
            index = end + 1 if end >= 0 else length
        elif char == "@":
            slots.append(None)
            index += 1
        elif char in "{}":
            # {}/} mark a verse brace; they are a position, never slot text.
            if char == "{":
                brace_at = len(slots)
            else:
                brace_close = len(slots)
            index += 1
        elif char in "-/":
            index += 1
        elif char == "~":
            index += 1
            if index >= length:
                continue
            if slots and slots[-1] is not None:
                slots[-1] = str(slots[-1]) + text[index]
            else:
                slots.append(text[index])
            index += 1
        elif char.isascii() and char.isalpha():
            end = index
            while end < length and text[end].isascii() and (
                text[end].isalpha() or text[end] in "'’"
            ):
                end += 1
            slots.append(text[index:end])
            index = end
        elif is_punct(char):
            if slots and slots[-1] is not None:
                slots[-1] = str(slots[-1]) + char
            else:
                slots.append(char)
            index += 1
        else:
            slots.append(char)
            index += 1

    return LyricLine(
        voice=voice,
        raw=raw,
        source_line=source_line,
        slots=tuple(slots),
        annotation=annotation,
        brace_at=brace_at,
        brace_close=brace_close,
    )


def syllable_count(slot: str) -> int:
    """Upstream :1750-1755: only CJK-style single characters add a syllable.

    English letters, digits and punctuation are counted into the slot's text but
    never widen it, so ``"三，"`` stays one syllable while ``"一二三"`` is three.
    """
    return sum(
        1 for char in slot if not is_punct(char) and not (char.isascii() and char.isalnum())
    )


def adapt_lyrics(code: str) -> dict[int, LyricLine]:
    """Every lyric row of the plain score body, keyed by its source line number.

    The row *body* is re-read rather than taken from ``LyricLineModel.tokens``:
    the IR tokenizes lyrics for its own purposes (a trailing ``-`` glues onto a
    word, punctuation stays a token of its own), while upstream's law welds
    punctuation and ``~`` onto the current slot.  Commented rows are excluded by
    the same classification the §5 flush law uses.
    """
    return {
        row.line: parse_lyric(row.body, voice=row.voice, source_line=row.line)
        for row in classify_rows(code)
        if row.kind == "C"
    }


def system_slot_k(
    item: Item, lyrics: Mapping[int, LyricLine]
) -> list[list[int]]:
    """Upstream ``slot_k`` (:1736-1757): per voice row, per note slot, the widest verse.

    Clusters follow ``Item.order`` (source order): a voice row plus the lyric rows
    printed under it.  Each lyric row restarts its slot index at zero, so several
    verses share one slot space and the maximum wins.
    """
    counts: list[list[int]] = [[] for _ in item.voices]
    clusters: list[tuple[int, list[LyricLine]]] = []
    for kind, index in item.order:
        if kind == "Q":
            clusters.append((index, []))
        elif clusters:
            line = lyrics.get(item.lyric_lines[index])
            if line is not None:
                clusters[-1][1].append(line)
    for voice_index, lines in clusters:
        for line in lines:
            slot = 0
            for token in line.slots:
                if token is None:
                    slot += 1
                    continue
                extra = syllable_count(token)
                if slot >= len(counts[voice_index]):
                    counts[voice_index].append(extra)
                else:
                    counts[voice_index][slot] = max(counts[voice_index][slot], extra)
                slot += 1
    return counts

"""System and page decomposition (Tier B M2-3a) — upstream's flush law.

Law source: ``jianpu-spec/bin/jps2svg.py`` ``parse_jps`` :1194-1240.  A system is
a group of voice rows that share one horizontal grid; upstream breaks the group
on a blank line, on any unnumbered ``Q:`` row, and when numbered rows restart at
or below the highest voice already in the group after a lyric line.  ``[fenye]``
closes the page.  Upstream never measures anything to break: pagination is
source-driven, and that is the whole law (spec §5).

Only the *line structure* is re-read here (blank / ``#`` / ``[fenye]`` / ``Q``/``C``
prefix), never note syntax: the normalized IR keeps no blank lines, and a line
gap alone cannot tell a blank line from a commented-out row, which upstream
treats differently.  Element content still comes from ``normalize_code`` through
:mod:`octopus.render.upstream_engine.elements`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from octopus.normalization.types import ScoreModel
from octopus.render.upstream_engine.elements import QLine, adapt_rows

ItemKind = Literal["system", "pagebreak"]

# Upstream parse_jps :1203 line dispatch.
_ROW_RE = re.compile(r'^(?P<kind>Q|C)(?P<voice>\d*)("(?P<name>[^"]*)")?\s*:(?P<body>.*)$')
_HEADER_RE = re.compile(r"^[VBZDPJXH]\s*:")


@dataclass(frozen=True, slots=True)
class SourceRow:
    """One classified source line of the plain JPS body."""

    kind: str  # "Q", "C", "blank", "pagebreak" or "other"
    line: int
    numbered: bool = False
    voice: int = 1
    name: str = ""
    body: str = ""  # everything after the row label, as upstream reads it


def classify_rows(code: str) -> tuple[SourceRow, ...]:
    rows: list[SourceRow] = []
    for number, text in enumerate(code.splitlines(), 1):
        line = text.strip()
        if not line:
            rows.append(SourceRow("blank", number))
            continue
        if line.startswith("#") or _HEADER_RE.match(line):
            rows.append(SourceRow("other", number))
            continue
        if line == "[fenye]":
            rows.append(SourceRow("pagebreak", number))
            continue
        match = _ROW_RE.match(line)
        if match is None:
            rows.append(SourceRow("other", number))
            continue
        digits = match.group("voice")
        rows.append(
            SourceRow(
                match.group("kind"),
                number,
                numbered=bool(digits),
                voice=int(digits) if digits else 1,
                name=match.group("name") or "",
                body=match.group("body"),
            )
        )
    return tuple(rows)


@dataclass(slots=True)
class Item:
    """``('system', qlines, lyrics, order)`` / ``('pagebreak',)`` in upstream terms.

    ``order`` mirrors upstream's source-order list as ``("Q", voice index)`` /
    ``("C", lyric index)`` pairs; the vertical law (spec §4) stacks clusters in it.
    """

    kind: ItemKind = "system"
    voices: tuple[QLine, ...] = ()
    lyric_lines: tuple[int, ...] = ()
    order: tuple[tuple[str, int], ...] = ()

    @property
    def is_pagebreak(self) -> bool:
        return self.kind == "pagebreak"


@dataclass(slots=True)
class _Group:
    voices: list[QLine] = field(default_factory=list)
    lyrics: list[int] = field(default_factory=list)
    order: list[tuple[str, int]] = field(default_factory=list)
    numbered: bool = False
    max_voice: int = 0

    def item(self) -> Item:
        return Item(
            "system",
            tuple(self.voices),
            tuple(self.lyrics),
            tuple(self.order),
        )


def adapt_items(model: ScoreModel) -> tuple[Item, ...]:
    """The score as upstream's item list: systems of voice rows plus page breaks."""
    rows = _rows_by_source_line(model)
    items: list[Item] = []
    group = _Group()
    previous_kind: str | None = None

    def flush() -> None:
        if group.voices:  # upstream emits nothing for a lyric-only group (:1171)
            items.append(group.item())
        group.voices, group.lyrics, group.order = [], [], []
        group.numbered, group.max_voice = False, 0

    for row in classify_rows(model.code):
        if row.kind == "blank":
            if group.voices:
                flush()
            previous_kind = None
        elif row.kind == "pagebreak":
            flush()
            items.append(Item("pagebreak"))
            previous_kind = None
        elif row.kind == "Q":
            if group.voices and (
                not row.numbered
                or not group.numbered
                or (previous_kind == "C" and row.voice <= group.max_voice)
            ):
                flush()
            group.voices.append(rows.get(row.line) or QLine(voice=row.voice, name=row.name))
            group.order.append(("Q", len(group.voices) - 1))
            group.numbered = row.numbered
            group.max_voice = max(group.max_voice, row.voice)
            previous_kind = "Q"
        elif row.kind == "C":
            group.lyrics.append(row.line)
            group.order.append(("C", len(group.lyrics) - 1))
            previous_kind = "C"
    flush()
    return tuple(items)


def _rows_by_source_line(model: ScoreModel) -> dict[int, QLine]:
    rows: dict[int, QLine] = {}
    for page in model.pages:
        for system in page.systems:
            for voice in system.voices:
                for line in adapt_rows(voice):
                    if line.source_line is not None:
                        rows[line.source_line] = line
    return rows

"""Upstream page and header model (Tier B M2-6a): paper, scale, first baseline.

Law source: ``jianpu-spec/bin/jps2svg.py`` — ``PAGE_SIZES`` :61-66, ``Header``
:629-641, ``parse_key``/``parse_pai`` :1008-1026, the header branch of ``parse_jps``
:1235-1256, ``Renderer.__init__`` :1342-1344 and ``Renderer._render_header``
:1454-1528.

Nothing here draws. It answers the two questions the layout needs: which paper and
scale (``k = page_w / REF_W``), and where the first music row starts. The reference
puts that start at ``header_bottom + FIRST_GAP*k`` (``render()`` :1415-1417) with
continuation pages at ``PAGE_TOP*k`` (:1411-1413), and the **only** header field that
moves ``header_bottom`` is the tempo line (``AUTH_BOTTOM_J`` instead of
``AUTH_BOTTOM``, :1467-1468): titles, authors, the key/meter block and empty ``B:``/
``Z:`` rows are all drawn at fixed heights, so extra or missing header content never
lifts or pushes the music (:1456-1458 says so explicitly). The first system's
``DYN_PAD`` headroom is not part of this — it is the system advance in
:mod:`.vertical`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from octopus.normalization.types import ScoreModel
from octopus.render.upstream_engine.constants import (
    AUTH_BOTTOM,
    AUTH_BOTTOM_J,
    FIRST_GAP,
    PAGE_SIZES,
    PAGE_TOP,
    REF_W,
)

# Upstream parse_jps :1219 meter split.
_PAI_RE = re.compile(r"^(\d+\s*/\s*\d+)\s*(.*)$")


@dataclass(frozen=True, slots=True)
class Paper:
    """Upstream ``Renderer.page_w``/``page_h``/``k`` (:1342-1344)."""

    name: str = "A4"
    width: float = 0.0
    height: float = 0.0
    k: float = 1.0

    @classmethod
    def named(cls, name: str | None) -> Paper:
        width, height = PAGE_SIZES.get(name or "A4", PAGE_SIZES["A4"])
        return cls(name=name or "A4", width=float(width), height=float(height), k=width / REF_W)


@dataclass(frozen=True, slots=True)
class HeaderFacts:
    """Upstream ``Header``: what the description block declares, in source order."""

    version: str = ""
    titles: tuple[str, ...] = ()
    authors: tuple[str, ...] = ()
    key: str = ""
    key_acc: str = ""
    pai: str = ""
    pai_aux: str = ""
    tempo: str = ""
    tempo_num: str = ""
    number: str = ""
    page: str = "A4"

    @property
    def has_tempo(self) -> bool:
        return bool(self.tempo)


def parse_key(value: str) -> tuple[str, str]:
    """Upstream :1008-1016: the last letter is the key, any ``#``/``$`` the accidental."""
    accidental = ""
    letter = ""
    for char in value:
        if char in "#$":
            accidental = char
        elif char.isalpha():
            letter = char
    return letter.upper(), accidental


def parse_pai(value: str) -> tuple[str, str]:
    """Upstream :1019-1026: a main meter plus an optional auxiliary listing."""
    text = value.strip()
    match = _PAI_RE.match(text)
    if match is None:
        return text, ""
    return match.group(1).replace(" ", ""), match.group(2).strip().strip("()").strip()


def parse_headers(pairs: Sequence[tuple[str, str]]) -> HeaderFacts:
    """Fold ``prefix, value`` header pairs into upstream's ``Header`` fields.

    Upstream matches ``^([VBZDPJXH])\\s*:\\s*(.*)$`` on the line and strips the
    value (:1219-1235); the IR has already done that classification, so the prefix
    letter is the dispatch and the value is taken as-is.
    """
    version = ""
    titles: list[str] = []
    authors: list[str] = []
    key = key_acc = pai = pai_aux = tempo = tempo_num = number = ""
    page = "A4"
    for prefix, raw in pairs:
        value = raw.strip()
        if prefix == "V":
            version = value
        elif prefix == "B":
            titles.append(value)
        elif prefix == "Z":
            authors.append(value)
        elif prefix == "D":
            key, key_acc = parse_key(value)
        elif prefix == "P":
            pai, pai_aux = parse_pai(value)
        elif prefix == "J":
            tempo = value
            tempo_num = value if value.isdigit() else ""
        elif prefix == "X":
            number = value
        elif prefix == "H":
            page = value
    return HeaderFacts(
        version=version,
        titles=tuple(titles),
        authors=tuple(authors),
        key=key,
        key_acc=key_acc,
        pai=pai,
        pai_aux=pai_aux,
        tempo=tempo,
        tempo_num=tempo_num,
        number=number,
        page=page,
    )


def header_from_model(model: ScoreModel) -> HeaderFacts:
    """The score model's description block, in the vocabulary upstream uses."""
    return parse_headers([(header.prefix, header.value) for header in model.headers])


def header_bottom(facts: HeaderFacts, k: float) -> float:
    """Upstream ``_render_header`` return value (:1467-1468)."""
    return ((AUTH_BOTTOM_J if facts.has_tempo else AUTH_BOTTOM) + 0.0) * k


@dataclass(frozen=True, slots=True)
class PageGeometry:
    """Everything the page cursor needs: scale, page height and the two baselines."""

    paper: Paper
    first_base: float
    page_top: float

    @property
    def k(self) -> float:
        return self.paper.k

    @property
    def page_height(self) -> float:
        return self.paper.height

    @classmethod
    def for_score(cls, facts: HeaderFacts) -> PageGeometry:
        paper = Paper.named(facts.page)
        return cls(
            paper=paper,
            first_base=header_bottom(facts, paper.k) + FIRST_GAP * paper.k,
            page_top=PAGE_TOP * paper.k,
        )

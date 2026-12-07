"""Drawing (Tier B M2-6b, first increment): solved layout to OctoPus SVG pages.

Layout comes entirely from the transcribed laws (:mod:`.grid` for x, :mod:`.vertical`
for y); this module only turns those numbers into elements, and it does so in OctoPus's
own SVG vocabulary — glyph ``<use>`` references through :mod:`octopus.render.core.glyphs`,
serialized by :func:`octopus.render.svg_engine.serialize.render_svg_element` — because the
R2 target is accepted on **geometry**, not on markup (Owner decision 2026-12-06, D1-A).
The reference's ``<text>``/font-family markup is deliberately not mirrored.

Scope of this increment, exactly as spec §7 item 6 puts it: note digits, barlines and
lyric slots. Duration lines, octave dots, accidentals, ties/hairpins and the header block
are later slices; this is the page that lets the geometry scoreboard be measured end to
end (``tools/upstream_svg_census.py``).

Placement laws used here (``jianpu-spec/bin/jps2svg.py``): a barline sits at its measure
end (:1980 ``barx[vi][m] = (mend[m+1], bar)``) spanning ``BAR_UP`` above and ``BAR_DN``
below the row baseline (:129-130); lyric slots land under the notes that own them
(:2196-2210 — one slot per ``is_lyric_slot`` note, ``@`` skips a slot, the glyph starts
half a lyric size left of the note column); a hidden rest ``8`` gets no ink (:2333).
"""

from __future__ import annotations

from collections.abc import Sequence

from octopus.normalization.types import ScoreModel
from octopus.render.core.elements import SvgElement
from octopus.render.core.glyphs import note_glyph_id
from octopus.render.svg_engine.serialize import render_svg_element
from octopus.render.upstream_engine.constants import (
    BAR_DN,
    BAR_UP,
    LYRIC_SIZE,
    TEMP_DY,
    TEMP_DY_BZ,
)
from octopus.render.upstream_engine.elements import BarEl, NoteEl
from octopus.render.upstream_engine.grid import (
    SystemGrid,
    TempGrid,
    collect_temps,
    measure_coefs,
    note_x,
    temp_note_x,
)
from octopus.render.upstream_engine.lyrics import LyricLine, adapt_lyrics
from octopus.render.upstream_engine.page import PageGeometry, header_from_model
from octopus.render.upstream_engine.systems import Item, adapt_items
from octopus.render.upstream_engine.vertical import (
    NoteStyle,
    SystemVertical,
    clusters_of,
    layout_score,
)

INKLESS = (None, "", "8", "-")  # hidden rests and extensions draw no digit
Measure = tuple[list[NoteEl], BarEl | None]


def note_code(note: NoteEl) -> str:
    """OctoPus's ``code`` payload for a digit: pitch, accidental, octave marks."""
    code = f"{note.pitch}{note.acc}" if note.acc else str(note.pitch)
    if note.octave < 0:
        return code + "," * -note.octave
    return code + "'" * note.octave


def digit_glyph(pitch: str, font: str, *, small: bool = False) -> str:
    """Registry glyph id: the small ``bian`` family is how the {bz} scale is drawn."""
    if not small:
        return note_glyph_id(int(pitch), font)
    return f"shuzi_{font}_bian_{pitch}"


def digit_element(
    note: NoteEl, x: float, baseline: float, font: str, *, small: bool = False
) -> SvgElement | None:
    """One ``<use>`` glyph reference at the solved note position."""
    if note.pitch is None or note.pitch in INKLESS or not note.pitch.isdigit():
        return None
    return SvgElement(
        tag="use",
        source_event_index=None,
        layer="note",
        attrs=(
            ("x", f"{x:.6g}"),
            ("y", f"{baseline:.6g}"),
            ("xlink:href", f"#{digit_glyph(note.pitch, font, small=small)}"),
            ("code", note_code(note)),
            ("xmlns:xlink", "http://www.w3.org/1999/xlink"),
        ),
    )


def note_columns(grid: SystemGrid, measures: Sequence[Measure]) -> list[float]:
    """X of every lyric-owning note of one row, in reading order."""
    columns: list[float] = []
    for measure, (notes, bar) in enumerate(measures):
        _coefs, onsets = measure_coefs(notes, bar)
        for index, note in enumerate(notes):
            if note.is_lyric_slot:
                columns.append(note_x(grid, 0, measure, onsets[index]))
    return columns


def dsb_shift(temps: Sequence[TempGrid], voice: int, measure: int, k: float) -> float:
    """Upstream ``span_dy`` (:2015-2028, :2103): a ``{dsb}`` presses the main voice down."""
    for temp in temps:
        inside = temp.m0 <= measure < temp.m0 + temp.count
        if temp.voice == voice and temp.block.kind == "dsb" and inside:
            return TEMP_DY * k
    return 0.0


def temp_baseline(baseline: float, kind: str, k: float) -> float:
    """Upstream :2137-2139: the temp voice sits one line above its main row."""
    return baseline - (TEMP_DY if kind == "dsb" else TEMP_DY_BZ) * k


def row_elements(
    grid: SystemGrid,
    measures: Sequence[Measure],
    baseline: float,
    *,
    k: float,
    font: str,
    temps: Sequence[TempGrid] = (),
    voice: int = 0,
) -> list[SvgElement]:
    """Digits and barlines of one voice row."""
    elements: list[SvgElement] = []
    for measure, (notes, bar) in enumerate(measures):
        _coefs, onsets = measure_coefs(notes, bar)
        dy = dsb_shift(temps, voice, measure, k)
        for index, note in enumerate(notes):
            element = digit_element(
                note, note_x(grid, 0, measure, onsets[index]), baseline + dy, font
            )
            if element is not None:
                elements.append(element)
        if isinstance(bar, BarEl) and not bar.hide and bar.lines and measure + 1 < len(grid.mend):
            x = grid.mend[measure + 1]
            elements.append(
                SvgElement(
                    tag="line",
                    source_event_index=None,
                    layer="barline",
                    attrs=(
                        ("x1", f"{x:.6g}"),
                        ("y1", f"{baseline - BAR_UP * k:.6g}"),
                        ("x2", f"{x:.6g}"),
                        ("y2", f"{baseline + BAR_DN * k:.6g}"),
                        ("stroke", "#1b1b1b"),
                        ("stroke-width", f"{(2.4 if bar.lines > 1 else 1.5) * k:.6g}"),
                        ("code", "|" * bar.lines),
                    ),
                )
            )
    return elements


def temp_elements(
    grid: SystemGrid,
    temp: TempGrid,
    baseline: float,
    *,
    k: float,
    font: str,
) -> list[SvgElement]:
    """Digits of one ``{dsb}``/``{bz}`` voice, on the shared measure starts."""
    ink_baseline = temp_baseline(baseline, temp.block.kind, k)
    small = temp.block.kind == "bz"
    elements: list[SvgElement] = []
    for index, (notes, _bar) in enumerate(temp.measures):
        _coefs, onsets = measure_coefs(notes, _bar)
        for position, note in enumerate(notes):
            element = digit_element(
                note,
                temp_note_x(grid, temp, index, onsets[position]),
                ink_baseline,
                font,
                small=small,
            )
            if element is not None:
                elements.append(element)
    return elements


def lyric_elements(
    lyric: LyricLine, columns: Sequence[float], baseline: float, k: float
) -> list[SvgElement]:
    """Lyric slots under the notes that own them (:2196-2210)."""
    elements: list[SvgElement] = []
    slot = 0
    for token in lyric.slots:
        if token is None:
            slot += 1
            continue
        if slot >= len(columns):
            break
        elements.append(
            SvgElement(
                tag="text",
                source_event_index=None,
                layer="lyric",
                attrs=(
                    ("x", f"{columns[slot] - LYRIC_SIZE * k * 0.5:.6g}"),
                    ("y", f"{baseline:.6g}"),
                    ("text-anchor", "start"),
                    ("fill", "#1b1b1b"),
                    ("font-size", f"{LYRIC_SIZE * k:.6g}"),
                ),
                text=token,
            )
        )
        slot += 1
    return elements


def system_elements(
    item: Item,
    grid: SystemGrid,
    vertical: SystemVertical,
    lyrics: dict[int, LyricLine],
    *,
    font: str,
) -> list[SvgElement]:
    """Every element one system contributes to its page."""
    elements: list[SvgElement] = []
    clusters = clusters_of(item, lyrics)
    temps = collect_temps(item.voices, grid.nmeas)
    for position, cluster in enumerate(clusters):
        baseline = vertical.voice_y[position]
        if cluster.voice is None or baseline is None:
            continue
        line = item.voices[cluster.voice]
        elements.extend(
            row_elements(
                grid, line.measures, baseline, k=grid.k, font=font,
                temps=temps, voice=cluster.voice,
            )
        )
    for temp in temps:
        position = next(
            index for index, cluster in enumerate(clusters) if cluster.voice == temp.voice
        )
        voice_baseline = vertical.voice_y[position]
        if voice_baseline is None:
            continue
        elements.extend(temp_elements(grid, temp, voice_baseline, k=grid.k, font=font))
    for position, cluster in enumerate(clusters):
        if not cluster.lyrics or cluster.voice is None:
            continue
        columns = note_columns(grid, item.voices[cluster.voice].measures)
        for offset, lyric in enumerate(cluster.lyrics):
            elements.extend(
                lyric_elements(lyric, columns, vertical.lyric_y[position][offset], grid.k)
            )
    return elements


def render_pages(
    model: ScoreModel, *, note_font: str = "b", style: NoteStyle | None = None
) -> list[str]:
    """Every page of the score as an SVG string, positioned by the transcribed laws."""
    geometry = PageGeometry.for_score(header_from_model(model))
    items = adapt_items(model)
    lyrics = adapt_lyrics(model.code)
    layouts, verticals = layout_score(items, geometry=geometry, lyrics=lyrics, style=style)
    pages: list[list[SvgElement]] = [[]]
    for layout, vertical in zip(layouts, verticals, strict=True):
        pages[-1].extend(
            system_elements(
                items[vertical.item_index], layout.grid, vertical, lyrics, font=note_font
            )
        )
        following = vertical.item_index + 1
        if following < len(items) and items[following].is_pagebreak:
            pages.append([])
    return [_page(elements, geometry) for elements in pages]


def _page(body: Sequence[SvgElement], geometry: PageGeometry) -> str:
    width = f"{geometry.paper.width:.6g}"
    height = f"{geometry.paper.height:.6g}"
    return "\n".join(
        (
            f'<svg width="{width}" height="{height}" version="1.1" '
            f'viewBox="0 0 {width} {height}" encoding="UTF-8" '
            'xmlns="http://www.w3.org/2000/svg">',
            f'<rect x="0" y="0" height="{height}" width="{width}" fill="#ffffff" />',
            *(render_svg_element(element) for element in body),
            "</svg>",
        )
    )

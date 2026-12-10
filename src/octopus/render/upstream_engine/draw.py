"""Drawing (Tier B M2-6b, first increment): solved layout to OctoPus SVG pages.

Layout comes entirely from the transcribed laws (:mod:`.grid` for x, :mod:`.vertical`
for y); this module only turns those numbers into elements, and it does so in OctoPus's
own SVG vocabulary — glyph ``<use>`` references through :mod:`octopus.render.core.glyphs`,
serialized by :func:`octopus.render.svg_engine.serialize.render_svg_element` — because the
R2 target is accepted on **geometry**, not on markup (Owner decision 2026-12-06, D1-A).
The reference's ``<text>``/font-family markup is deliberately not mirrored.

Scope of this increment, exactly as spec §7 item 6 puts it: note digits, barlines,
lyric slots, grace groups, tuplet numbers, repeat-ending brackets with their
numbers, and temporary time signatures. Duration lines, octave dots, accidentals,
tie/hairpin arcs and the header block are later slices; this is the page that lets
the geometry scoreboard be measured end to end (``tools/upstream_svg_census.py``).

Placement laws used here (``jianpu-spec/bin/jps2svg.py``): a barline sits at its measure
end (:1980 ``barx[vi][m] = (mend[m+1], bar)``) spanning ``BAR_UP`` above and ``BAR_DN``
below the row baseline (:129-130); lyric slots land under the notes that own them
(:2196-2210 — one slot per ``is_lyric_slot`` note, ``@`` skips a slot, the glyph starts
half a lyric size left of the note column); a hidden rest ``8`` gets no ink (:2333);
grace groups hang off their host note digit (:2367-2371, :2462-2499 — see
:func:`grace_elements`).
"""

from __future__ import annotations

from collections.abc import Sequence

from octopus.normalization.types import ScoreModel
from octopus.render.core.elements import SvgElement
from octopus.render.core.glyphs import load_glyph, note_glyph_id
from octopus.render.svg_engine.serialize import render_svg_element
from octopus.render.upstream_engine.constants import (
    BAR_DN,
    BAR_UP,
    DOT_R,
    FUDIAN_DX,
    FUDIAN_R,
    FUDIAN_Y,
    GLYPH_EXTENT,
    GRACE_BASE,
    GRACE_DOT_DOWN,
    GRACE_DOT_R,
    GRACE_DOT_STEP,
    GRACE_DOT_UP,
    GRACE_DX,
    GRACE_GROUP_STEP,
    GRACE_INK_SCALE,
    GRACE_SIZE,
    GRACE_SLASH_STEP,
    GRACE_SLASH_W,
    GRACE_SLASH_Y,
    GRACE_STEP,
    GRACE_UNDER,
    HAIRPIN_HALF,
    HAIRPIN_PLUS,
    HAIRPIN_REACH,
    HAIRPIN_RISE,
    HAIRPIN_STROKE,
    HOOK_ANCHOR,
    HOOK_RISE,
    HOUSE_GAP,
    HOUSE_TARGET_EXTENT,
    HOUSE_TICK,
    LYRIC_SIZE,
    MUSIC_L,
    OCT_HIGH,
    OCT_LOW,
    OCT_STEP,
    PAI_INK_SCALE,
    PAI_SINK_RATIO,
    PAI_SIZE,
    PAI_TEXT_RATIO,
    SMALL,
    TEMP_DY,
    TEMP_DY_BZ,
    TEXT_SINK,
    TIE_ARC_STROKE,
    TIE_CTRL,
    TIE_FLAT_MIN,
    TIE_INSET,
    TIE_LINE_STROKE,
    TUP_NUM_DY,
    TUP_NUM_SIZE,
    UL_GAP,
    UL_Y,
    UNIT_PAI,
    ink_scale_for,
)
from octopus.render.upstream_engine.elements import BarEl, Grace, NoteEl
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
from octopus.render.upstream_engine.systems import Item, QLine, adapt_items
from octopus.render.upstream_engine.ties import (
    tie_carries,
    tie_obstacle,
    tie_specs,
)
from octopus.render.upstream_engine.vertical import (
    NoteStyle,
    SystemVertical,
    clusters_of,
    layout_score,
)

INKLESS = (None, "", "8", "-")  # hidden rests and extensions draw no digit
Measure = tuple[list[NoteEl], BarEl | None]


def ink_transform(x: float, y: float, scale: float) -> str | None:
    """Scale a centered glyph about its own anchor, the reference's own idiom (:2317-2321).

    ``translate(x,y) scale(s) translate(-x,-y)`` composes with ``<use>``\'s own ``x``/``y``
    into ``translate(x,y) scale(s)``, so the ink stays centered on ``(x, y)`` at the new
    extent -- which is also why the sink does not move when the extent changes.
    """
    if abs(scale - 1.0) < 1e-9:
        return None
    return (
        f"translate({x:.6g},{y:.6g}) scale({scale:.6g}) translate({-x:.6g},{-y:.6g})"
    )


def number_element(
    href: str,
    code: str,
    x: float,
    y: float,
    *,
    layer: str = "construct",
    ink_scale: float = 1.0,
) -> SvgElement:
    """One registry number glyph — tuplet and ending numbers share this shape.

    The reference draws both as ``<text>``, so the anchor is that text's ink
    center: ``ink_y`` with the element's own font size.
    """
    attrs: list[tuple[str, str]] = [
        ("x", f"{x:.6g}"),
        ("y", f"{y:.6g}"),
        ("xlink:href", f"#{href}"),
        ("code", code),
        ("xmlns:xlink", "http://www.w3.org/1999/xlink"),
    ]
    transform = ink_transform(x, y, ink_scale)
    if transform is not None:
        attrs.append(("transform", transform))
    return SvgElement(
        tag="use", source_event_index=None, layer=layer, attrs=tuple(attrs)
    )


def tuplet_number_elements(
    notes: Sequence[NoteEl], idpos: dict[int, tuple[float, float]], k: float
) -> list[SvgElement]:
    """The multi-tuplet count at each arc's midpoint (:2908-2916).

    The white backing that punches the notch in the arc is baked into the
    ``lianyin_shuzi_*`` registry glyph. The reference writes ``str(count)``, so
    counts of ten or more are multi-character text the scoreboard never counts;
    they arrive with the tie-arc slice.
    """
    elements: list[SvgElement] = []
    for spec in tie_specs(notes):
        if not spec.multi:
            continue
        start = idpos.get(id(spec.start))
        end = idpos.get(id(spec.end))
        digit = str(spec.count)
        if start is None or end is None or len(digit) != 1:
            continue
        # The arc sits ``spec.lift`` over the row; the number's center is
        # ``TUP_NUM_DY`` above the arc (:160, :2913) and its text baseline 4.0*k
        # lower on an 11*k font (:2916).
        text_y = min(start[1], end[1]) - (spec.lift + TUP_NUM_DY - 4.0) * k
        mid = (start[0] + end[0]) / 2.0
        elements.append(
            number_element(
                f"lianyin_shuzi_{digit}", digit, mid, ink_y(text_y, TUP_NUM_SIZE * k)
            )
        )
    return elements


def ending_number_element(text: str, x: float, y: float, k: float) -> SvgElement:
    """A house number under the bracket's left end (:2953-2955).

    The reference anchors plain sans text at ``start``; our registry carries the
    purpose-built ``linshi_paihao_shuzi_*`` digits, with the small and ordinary
    note families as fallbacks for the endings it lacks. Those outlines are 0.65 of
    an ordinary digit while the reference writes ``SMALL`` (0.5), so the family
    carries a D6-B extent factor; the multi-character fallback is text at the
    reference's own size and needs none.
    """
    if len(text) != 1 or not text.isdigit():
        return SvgElement(
            tag="text",
            source_event_index=None,
            layer="house",
            attrs=(
                ("x", f"{x:.6g}"),
                ("y", f"{y:.6g}"),
                ("text-anchor", "start"),
                ("fill", "#1b1b1b"),
                ("font-size", f"{SMALL * k:.6g}"),
            ),
            text=text,
        )
    for glyph, family in (
        (f"linshi_paihao_shuzi_{text}", "linshi"),
        (f"shuzi_b_bian_{text}", "bian"),
        (f"shuzi_b_{text}", "ordinary"),
    ):
        if load_glyph(glyph) is not None:
            return number_element(
                glyph,
                text,
                x,
                ink_y(y, SMALL * k),
                layer="house",
                ink_scale=ink_scale_for(GLYPH_EXTENT[family], HOUSE_TARGET_EXTENT),
            )
    raise AssertionError(f"no number glyph for {text!r}")


def ink_y(text_y: float, font_size: float) -> float:
    """Where to anchor a centered registry glyph for reference text at ``text_y``.

    The reference puts a text baseline at ``text_y`` and its ink center half a cap
    above it -- ``0.36`` of *that* text's size (:2335, and :2916 where ``+4.0 * k``
    on an ``11 * k`` number is the same ratio). Our glyphs are authored centered on
    their anchor, so the anchor is the reference ink center.
    """
    return text_y - TEXT_SINK * font_size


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
    note: NoteEl,
    x: float,
    baseline: float,
    font: str,
    *,
    small: bool = False,
    ink_scale: float = 1.0,
) -> SvgElement | None:
    """One ``<use>`` glyph reference at the solved note position.

    ``ink_scale`` is D6-B: the residual factor between the reference's extent for this
    family and the registry small family's own 0.8. It is applied about the anchor, so
    the position law and the sink stay untouched.
    """
    if note.pitch is None or note.pitch in INKLESS or not note.pitch.isdigit():
        return None
    attrs: list[tuple[str, str]] = [
        ("x", f"{x:.6g}"),
        ("y", f"{baseline:.6g}"),
        ("xlink:href", f"#{digit_glyph(note.pitch, font, small=small)}"),
        ("code", note_code(note)),
        ("xmlns:xlink", "http://www.w3.org/1999/xlink"),
    ]
    transform = ink_transform(x, baseline, ink_scale)
    if transform is not None:
        attrs.append(("transform", transform))
    return SvgElement(
        tag="use", source_event_index=None, layer="note", attrs=tuple(attrs)
    )


def grace_elements(
    note: NoteEl, cx: float, baseline: float, *, k: float, font: str
) -> list[SvgElement]:
    """A host note's grace groups, front left and back right (:2367-2371).

    Each group's *closest* digit sits ``GRACE_DX`` from the host center, and each
    further group cedes another ``GRACE_GROUP_STEP``. A hidden rest host gets no
    ink at all (:2332) — including its graces — which is the reference's only
    skip: hold ``-`` hosts draw theirs, temp voices draw theirs unscaled.
    """
    if note.pitch is None or note.pitch in ("", "8"):
        return []
    elements: list[SvgElement] = []
    for i, group in enumerate(note.grace_front):
        group_cx = cx - (GRACE_DX + i * GRACE_GROUP_STEP) * k
        elements.extend(_grace_group(group, group_cx, baseline, back=False, k=k, font=font))
    for i, group in enumerate(note.grace_back):
        group_cx = cx + (GRACE_DX + i * GRACE_GROUP_STEP) * k
        elements.extend(_grace_group(group, group_cx, baseline, back=True, k=k, font=font))
    return elements


def _grace_group(
    group: Sequence[Grace], cx: float, nb: float, *, back: bool, k: float, font: str
) -> list[SvgElement]:
    """One group: small digits, slash lines, octave dots and a hook (:2462-2499).

    ``cx`` is the center of the digit nearest the host; the group recedes from the
    host in ``GRACE_STEP`` strides, so a front group runs right-to-left and a back
    group left-to-right in reading order.
    """
    if not group:
        return []
    if back:
        xs = [cx + i * GRACE_STEP * k for i in range(len(group))]
    else:
        xs = sorted(cx - i * GRACE_STEP * k for i in range(len(group)))
    base = nb - GRACE_BASE * k
    elements: list[SvgElement] = []
    left = xs[0] - GRACE_UNDER * k
    right = xs[-1] + GRACE_UNDER * k
    for level in range(1 + max(grace.slashes for grace in group)):  # bottom up
        y = nb - (GRACE_SLASH_Y - level * GRACE_SLASH_STEP) * k
        elements.append(
            SvgElement(
                tag="line",
                source_event_index=None,
                layer="grace",
                attrs=(
                    ("x1", f"{left:.6g}"),
                    ("y1", f"{y:.6g}"),
                    ("x2", f"{right:.6g}"),
                    ("y2", f"{y:.6g}"),
                    ("stroke", "#1b1b1b"),
                    ("stroke-width", f"{GRACE_SLASH_W * k:.6g}"),
                    ("stroke-linecap", "round"),
                ),
            )
        )
    radius = DOT_R * GRACE_DOT_R * k
    # The reference grace digit is plain text on the grace baseline with no nominal
    # centering of its own (:2479, ``size = GRACE_SIZE * k``), so its ink center is
    # 0.36 * GRACE_SIZE above that baseline -- a different amount from the main
    # digit's (:2335), because the font is smaller.
    digit_y = ink_y(base, GRACE_SIZE * k)
    for x, grace in zip(xs, group, strict=True):
        digit = digit_element(
            NoteEl(pitch=grace.digit, octave=grace.octave),
            x,
            digit_y,
            font,
            small=True,
            ink_scale=GRACE_INK_SCALE,
        )
        if digit is not None:
            elements.append(digit)
        for i in range(grace.octave):
            elements.append(
                _grace_dot(x, base - (GRACE_DOT_UP + i * GRACE_DOT_STEP) * k, radius)
            )
        for i in range(-grace.octave):
            elements.append(
                _grace_dot(x, base + (GRACE_DOT_DOWN + i * GRACE_DOT_STEP) * k, radius)
            )
    elements.append(
        _grace_hook(xs[-1] if not back else xs[0], nb, back=back, k=k)
    )
    return elements


def _grace_dot(x: float, y: float, radius: float) -> SvgElement:
    return SvgElement(
        tag="circle",
        source_event_index=None,
        layer="grace",
        attrs=(
            ("cx", f"{x:.6g}"),
            ("cy", f"{y:.6g}"),
            ("r", f"{radius:.6g}"),
            ("fill", "#1b1b1b"),
        ),
    )


def _grace_hook(gx: float, nb: float, *, back: bool, k: float) -> SvgElement:
    """The small stroke curving from under the innermost digit toward the host
    (reference ``yiyinxian_qian``, :2491-2499)."""
    sgn = -1.0 if back else 1.0
    start_x, start_y = gx - 0.5 * k, nb - 9.0 * k
    control_x, control_y = gx + sgn * 1.2 * k, nb - 5.0 * k
    end_x, end_y = gx + sgn * 4.4 * k, nb - 4.4 * k
    return SvgElement(
        tag="path",
        source_event_index=None,
        layer="grace",
        attrs=(
            (
                "d",
                f"M {start_x:.2f} {start_y:.2f} C {start_x:.2f} {start_y:.2f} "
                f"{control_x:.2f} {control_y:.2f} {end_x:.2f} {end_y:.2f}",
            ),
            ("fill", "none"),
            ("stroke", "#1b1b1b"),
            ("stroke-width", f"{GRACE_SLASH_W * k:.6g}"),
            ("stroke-linecap", "round"),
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


def span_any(temps: Sequence[TempGrid], voice: int, measure: int) -> bool:
    """Upstream ``span_any`` (:2008-2013): any temp block at all, ``{bz}`` included."""
    return any(
        temp.voice == voice and temp.m0 <= measure < temp.m0 + temp.count for temp in temps
    )


def span_closes(temps: Sequence[TempGrid], voice: int, measure: int) -> bool:
    """Upstream ``span_end`` (:2029-2033): a temp block's last measure."""
    return any(
        temp.voice == voice and measure == temp.m0 + temp.count - 1 for temp in temps
    )


def temp_up(temps: Sequence[TempGrid], voice: int, measure: int, k: float) -> float:
    """Upstream ``temp_up`` (:2015-2027), with its ``m`` filter: how far that measure's
    temp row sits above the main baseline (the tallest block covering the measure)."""
    up = 0.0
    for temp in temps:
        if temp.voice != voice or not (temp.m0 <= measure < temp.m0 + temp.count):
            continue
        up = max(up, (TEMP_DY if temp.block.kind == "dsb" else TEMP_DY_BZ) * k)
    return up


def bar_rows(
    grid: SystemGrid,
    temps: Sequence[TempGrid],
    voice: int,
    measure: int,
    baseline: float,
    k: float,
) -> list[float]:
    """The rows one measure's barline is drawn on (:2112-2126).

    A ``{dsb}`` or ``{bz}`` span makes the barline belong to two rows at once — the main
    row (pressed down only for ``{dsb}``) and the temp row above it — and the reference
    draws the whole bar twice, strokes **and** repeat dots, because ``_draw_bar`` owns both.
    Where a span closes on a measure that is not the system's last, the bar returns to the
    bare baseline, which is why this is a per-measure list rather than the shifted baseline
    its own notes use: on that measure the notes and the barline deliberately disagree.
    """
    if span_closes(temps, voice, measure) and measure + 1 < grid.nmeas:
        return [baseline]
    shift = dsb_shift(temps, voice, measure, k)
    if span_any(temps, voice, measure):
        return [baseline + shift, baseline - temp_up(temps, voice, measure, k)]
    return [baseline + shift]


def pai_elements(bar: BarEl, cx: float, nb: float, u: float, k: float) -> list[SvgElement]:
    """A temporary time signature right of its barline (:2543-2554).

    The fraction hangs at the row line itself — bar at ``nb``, numerator ``10k``
    above and denominator ``10k`` below, each text baseline sunk ``fs*0.35`` of
    ``fs = PAI_SIZE*k*1.1`` — and the measure's first note cedes ``UNIT_PAI``
    units (grid.py already does). Both digits are ``<text>`` in the reference,
    so the scoreboard counts them, and their glyphs are anchored at the reference
    ink center like every other digit. Multi-character members are plain text there
    and uncounted.
    """
    if not bar.pai or "/" not in bar.pai:
        return []
    if bar.hide and not bar.hide_space:  # _draw_bar's own guard (:2505)
        return []
    numerator, denominator = bar.pai.split("/", 1)
    font_size = PAI_SIZE * k * PAI_TEXT_RATIO
    px = cx + UNIT_PAI * u
    elements = [house_line(px - 6.9 * k, nb, px + 6.9 * k, nb, k, width=1.0)]
    for token, y in (
        (numerator, nb - 10.0 * k + font_size * PAI_SINK_RATIO),
        (denominator, nb + 10.0 * k + font_size * PAI_SINK_RATIO),
    ):
        if len(token) == 1 and token.isdigit():
            elements.append(
                number_element(
                    digit_glyph(token, "b", small=True),
                    token,
                    px,
                    ink_y(y, font_size),
                    ink_scale=PAI_INK_SCALE,
                )
            )
        else:
            elements.append(
                SvgElement(
                    tag="text",
                    source_event_index=None,
                    layer="construct",
                    attrs=(
                        ("x", f"{px:.6g}"),
                        ("y", f"{y:.6g}"),
                        ("text-anchor", "middle"),
                        ("fill", "#1b1b1b"),
                        ("font-size", f"{font_size:.6g}"),
                    ),
                    text=token,
                )
            )
    return elements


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
    """Digits, barlines and tuplet numbers of one voice row."""
    elements: list[SvgElement] = []
    row_notes: list[NoteEl] = []
    idpos: dict[int, tuple[float, float]] = {}
    for measure, (notes, bar) in enumerate(measures):
        _coefs, onsets = measure_coefs(notes, bar)
        dy = dsb_shift(temps, voice, measure, k)
        placed: list[tuple[float, NoteEl]] = []
        for index, note in enumerate(notes):
            x = note_x(grid, 0, measure, onsets[index])
            element = digit_element(note, x, baseline + dy, font)
            if element is not None:
                elements.append(element)
            elements.extend(grace_elements(note, x, baseline + dy, k=k, font=font))
            elements.extend(dot_elements(note, x, baseline + dy, k))
            placed.append((x, note))
            row_notes.append(note)
            idpos[id(note)] = (x, baseline + dy)
        elements.extend(underline_elements(placed, baseline + dy, onsets, k))
        if isinstance(bar, BarEl) and not (bar.hide and not bar.hide_space):
            if bar.lines and measure + 1 < len(grid.mend):
                x = grid.mend[measure + 1]
                # The barline belongs to one row, or to two when a temp span covers the
                # measure — see bar_rows (:2112-2126). Each row gets the complete bar:
                # strokes and repeat dots together, exactly as _draw_bar emits them.
                for bar_nb in bar_rows(grid, temps, voice, measure, baseline, k):
                    elements.extend(barline_elements(bar, x, bar_nb, k))
                    elements.extend(repeat_dot_elements(bar, x, bar_nb, k))
            if measure + 1 < len(grid.mend):
                elements.extend(
                    pai_elements(bar, grid.mend[measure + 1], baseline + dy, grid.u, k)
                )
    elements.extend(tuplet_number_elements(row_notes, idpos, k))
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
    row_notes: list[NoteEl] = []
    idpos: dict[int, tuple[float, float]] = {}
    for index, (notes, _bar) in enumerate(temp.measures):
        _coefs, onsets = measure_coefs(notes, _bar)
        placed: list[tuple[float, NoteEl]] = []
        for position, note in enumerate(notes):
            x = temp_note_x(grid, temp, index, onsets[position])
            element = digit_element(note, x, ink_baseline, font, small=small)
            if element is not None:
                elements.append(element)
            # A temp voice is drawn through the same note routine, so its octave and
            # augmentation dots come along too (:2141-2146). For {bz} the reference
            # scales them inside the note group, which leaves their own attributes at
            # the unscaled values (:2317-2321); we emit the same unscaled circle, and
            # the extent difference is the one D6-B already documents for that family.
            # The reference scales a {bz} group about the host anchor, which leaves
            # every child's x/y attributes at the unscaled coordinates (:2322-2331);
            # emitting the graces unscaled matches those attributes exactly.
            elements.extend(grace_elements(note, x, ink_baseline, k=k, font=font))
            placed.append((x, note))
            row_notes.append(note)
            idpos[id(note)] = (x, ink_baseline)
        # ...and its own duration lines, on the temp baseline (:2146).
        elements.extend(underline_elements(placed, ink_baseline, onsets, k))
    # Ties of a temp block are drawn against the block's own note positions (:2148).
    elements.extend(tuplet_number_elements(row_notes, idpos, k))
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


def house_line(
    x1: float, y1: float, x2: float, y2: float, k: float, width: float = 1.2
) -> SvgElement:
    return SvgElement(
        tag="line",
        source_event_index=None,
        layer="house",
        attrs=(
            ("x1", f"{x1:.6g}"),
            ("y1", f"{y1:.6g}"),
            ("x2", f"{x2:.6g}"),
            ("y2", f"{y2:.6g}"),
            ("stroke", "#1b1b1b"),
            ("stroke-width", f"{width * k:.6g}"),
            ("stroke-linecap", "round"),
        ),
    )


def house_elements(
    voices: Sequence[QLine], grid: SystemGrid, house_y: float, k: float
) -> list[SvgElement]:
    """Repeat-ending brackets and their numbers (:2920-2967).

    One scan per system: at each measure the first voice that has a barline owns
    the house flags there, exactly as upstream reads ``q.measures[m][1]``; the
    bracket closes at the measure end with two hanging ticks and the number below
    its left end. Consecutive houses sharing one barline each cede ``HOUSE_GAP/2``.
    """
    elements: list[SvgElement] = []
    half = HOUSE_GAP * k / 2.0
    open_bar: BarEl | None = None
    xa = 0.0
    last_end: float | None = None
    for measure in range(grid.nmeas):
        bar: BarEl | None = None
        for line in voices:
            measures = line.measures
            if measure < len(measures) and measures[measure][1] is not None:
                bar = measures[measure][1]
                break
        if bar is None or measure + 1 >= len(grid.mend):
            continue
        if bar.house_close and open_bar is not None:
            xb = grid.mend[measure + 1]
            xe = xb - (half if bar.house_open else 0.0)
            elements.append(house_line(xa, house_y, xe, house_y, k))
            elements.append(house_line(xa, house_y, xa, house_y + HOUSE_TICK * k, k))
            if not (bar.house_unclosed or open_bar.house_unclosed):
                elements.append(house_line(xe, house_y, xe, house_y + HOUSE_TICK * k, k))
            if open_bar.house_text:
                elements.append(
                    ending_number_element(
                        open_bar.house_text,
                        xa + 3 * k,
                        house_y + (HOUSE_TICK + 6) * k,
                        k,
                    )
                )
            open_bar = None
            last_end = xb
        if bar.house_open:
            open_bar = bar
            x0 = grid.mend[measure + 1]
            if last_end is not None and abs(x0 - last_end) < 1.0:
                x0 += half
            xa = x0
    return elements


def system_elements(
    item: Item,
    grid: SystemGrid,
    vertical: SystemVertical,
    lyrics: dict[int, LyricLine],
    *,
    font: str,
    carries: dict[int, tuple[int, int]] | None = None,
) -> list[SvgElement]:
    """Every element one system contributes to its page."""
    elements: list[SvgElement] = []
    clusters = clusters_of(item, lyrics)
    temps = collect_temps(item.voices, grid.nmeas)
    idpos: dict[int, tuple[float, float]] = {}
    drawn_rows: list[tuple[QLine, float]] = []
    for position, cluster in enumerate(clusters):
        baseline = vertical.voice_y[position]
        if cluster.voice is None or baseline is None:
            continue
        line = item.voices[cluster.voice]
        idpos.update(
            row_idpos(grid, line.measures, baseline, k=grid.k, temps=temps,
                      voice=cluster.voice)
        )
        elements.extend(
            row_elements(
                grid, line.measures, baseline, k=grid.k, font=font,
                temps=temps, voice=cluster.voice,
            )
        )
        drawn_rows.append((line, baseline))
    for temp in temps:
        position = next(
            index for index, cluster in enumerate(clusters) if cluster.voice == temp.voice
        )
        voice_baseline = vertical.voice_y[position]
        if voice_baseline is None:
            continue
        elements.extend(temp_elements(grid, temp, voice_baseline, k=grid.k, font=font))
        for measure_index, (notes, _bar) in enumerate(temp.measures):
            _coefs, onsets = measure_coefs(notes, _bar)
            for note_index, note in enumerate(notes):
                idpos[id(note)] = (
                    temp_note_x(grid, temp, measure_index, onsets[note_index]),
                    temp_baseline(voice_baseline, temp.block.kind, grid.k),
                )
    if vertical.house_y is not None:
        elements.extend(house_elements(item.voices, grid, vertical.house_y, grid.k))
    # Hairpins are drawn per voice row, on that row's baseline (:2113).
    for line, baseline in drawn_rows:
        elements.extend(hairpins_for_row(line.elements, idpos, baseline, grid.k))
    # Ties come after every voice is placed, because a tie may span rows of the same
    # voice and the hooks need the system's right edge (:2186-2189).
    for line, _baseline in drawn_rows:
        carry_in, carry_out = (carries or {}).get(id(line), (0, 0))
        elements.extend(
            tie_row_primitives(
                line.elements, idpos, grid.k,
                carry_in=carry_in, carry_out=carry_out, right=grid.right + 1.0 * grid.k,
            )
        )
    # Temp blocks draw their own ties with no carry (:2148).
    for temp in temps:
        elements.extend(tie_row_primitives(temp.block.elements, idpos, grid.k))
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
    carries = tie_carries(items)
    # Page membership is the vertical layout's: an explicit ``[fenye]`` and the
    # overflow fallback (:1661-1668) both advance ``SystemVertical.page``, and each
    # system's baselines are already page-relative.
    pages: list[list[SvgElement]] = [[]]
    for layout, vertical in zip(layouts, verticals, strict=True):
        while len(pages) <= vertical.page:
            pages.append([])
        pages[vertical.page].extend(
            system_elements(
                items[vertical.item_index], layout.grid, vertical, lyrics,
                font=note_font, carries=carries,
            )
        )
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


# --- ties and hairpins (:2606-2622, :2808-2912) ------------------------------------


def _stroke(width: float, k: float) -> tuple[tuple[str, str], ...]:
    return (("stroke", "#1b1b1b"), ("stroke-width", f"{width * k:.2f}px"))


def _polyline(x1: float, y1: float, x2: float, y2: float, width: float, k: float,
              *, layer: str) -> SvgElement:
    return SvgElement(
        tag="line",
        source_event_index=None,
        layer=layer,
        attrs=(
            ("x1", f"{x1:.6g}"),
            ("y1", f"{y1:.6g}"),
            ("x2", f"{x2:.6g}"),
            ("y2", f"{y2:.6g}"),
            *_stroke(width, k),
            ("stroke-linecap", "round"),
        ),
    )


def _path(d: str, width: float, k: float, *, layer: str, fill: bool = False) -> SvgElement:
    """A stroked path. The tie arc deliberately carries **no** ``fill`` (:2903): the
    reference relies on the default fill to close the 1 px gap between its two reversed
    subpaths, which is what makes the arc look slightly thicker than its 0.5 px stroke."""
    attrs: list[tuple[str, str]] = [("d", d), *_stroke(width, k)]
    if fill:
        attrs.append(("fill", "none"))
    attrs.append(("stroke-linecap", "round"))
    return SvgElement(
        tag="path", source_event_index=None, layer=layer, attrs=tuple(attrs)
    )


def hook_path(x: float, y: float, k: float, *, left: bool = True) -> SvgElement:
    """The end hooks of a long tie, ``lianyinxian_zuo`` / ``_you`` (:2808-2827).

    Starts at ``(x + 0.75k, y + 0.75k)`` and falls 11.5 px away and 8.9 px down, landing
    just above the note center.
    """
    sx, sy = x + 0.75 * k, y + 0.75 * k
    if left:
        c1x, c1y, ex, ey = x - 7.64 * k, y + 1.32 * k, x - 11.47 * k, y + 9.63 * k
    else:
        c1x, c1y, ex, ey = x + 8.39 * k, y + 1.32 * k, x + 11.87 * k, y + 9.63 * k
    return _path(
        f"M {sx:.2f} {sy:.2f} C {sx:.2f} {sy:.2f} {c1x:.2f} {c1y:.2f} {ex:.2f} {ey:.2f}",
        TIE_LINE_STROKE,
        k,
        layer="tie",
        fill=True,
    )


def tie_primitives(a: tuple[float, float], b: tuple[float, float], lift: float,
                   multi: bool, k: float, level: int = 0) -> list[SvgElement]:
    """One tie: the thin double-run arc, or a flat line with end hooks (:2875-2911)."""
    x1, y1 = a
    x2, y2 = b
    y = min(y1, y2) - lift * k
    if multi or abs(x2 - x1) <= TIE_FLAT_MIN * k:
        x1 += TIE_INSET * k
        x2 -= TIE_INSET * k
        span = abs(x2 - x1)
        sgn = 1.0 if x2 > x1 else -1.0
        offset = 0.3 * span - 0.4 * k
        c1, c2 = x1 + sgn * offset, x2 - sgn * offset
        top = TIE_CTRL * k
        path = (
            f"M {x1:.2f} {y:.2f} C {c1:.2f} {y - top:.2f} {c2:.2f} {y - top:.2f} "
            f"{x2:.2f} {y:.2f} "
            f"M {x2:.2f} {y:.2f} C {c2:.2f} {y - top + k:.2f} {c1:.2f} "
            f"{y - top + k:.2f} {x1:.2f} {y:.2f}"
        )
        return [_path(path, TIE_ARC_STROKE, k, layer="tie")]
    ay = y + 4.0 * level * k - HOOK_RISE * k
    return [
        hook_path(x1 + HOOK_ANCHOR * k, ay, k, left=True),
        hook_path(x2 - HOOK_ANCHOR * k, ay, k, left=False),
        _polyline(
            x1 + (HOOK_ANCHOR + 0.8) * k,
            ay + 0.75 * k,
            x2 - (HOOK_ANCHOR - 1.0) * k,
            ay + 0.75 * k,
            TIE_LINE_STROKE,
            k,
            layer="tie",
        ),
    ]


def hairpin_primitives(
    start: NoteEl,
    a: tuple[float, float] | None,
    b: tuple[float, float] | None,
    nb: float,
    k: float,
) -> list[SvgElement]:
    """The ``<`` / ``>`` wedge: two open diagonals, unclosed at the wide end (:2606-2622).

    Spans 7 px beyond each note center, apex ``30 + 7 * plus`` above the row, half
    opening 5 px. ``plus`` comes from the source's ``<+`` form and lifts the wedge so a
    second hairpin on the same span clears the first.
    """
    cresc = start.cresc
    if cresc is None or a is None or b is None:
        return []
    shape, plus = cresc
    x1, x2 = a[0] - HAIRPIN_REACH * k, b[0] + HAIRPIN_REACH * k
    y = nb - (HAIRPIN_RISE + HAIRPIN_PLUS * plus) * k
    sp = HAIRPIN_HALF * k
    ax, bx = (x1, x2) if shape == "<" else (x2, x1)
    return [
        _polyline(ax, y, bx, y - sp, HAIRPIN_STROKE, k, layer="hairpin"),
        _polyline(ax, y, bx, y + sp, HAIRPIN_STROKE, k, layer="hairpin"),
    ]


def hairpins_for_row(
    elements_row: Sequence[object], idpos: dict[int, tuple[float, float]], nb: float, k: float
) -> list[SvgElement]:
    """Upstream ``_draw_hairpins`` (:2595-2606): pair ``<`` with the next ``!``."""
    elements: list[SvgElement] = []
    start: NoteEl | None = None
    for element in elements_row:
        if not isinstance(element, NoteEl):
            continue
        if element.cresc and start is None:
            start = element
        if element.cresc_end and start is not None:
            elements.extend(
                hairpin_primitives(start, idpos.get(id(start)), idpos.get(id(element)), nb, k)
            )
            start = None
    return elements


def tie_row_primitives(
    row_elements: Sequence[object],
    idpos: dict[int, tuple[float, float]],
    k: float,
    *,
    carry_in: int = 0,
    carry_out: int = 0,
    right: float | None = None,
) -> list[SvgElement]:
    """Upstream ``_draw_ties`` (:2844-2873): the row's ties plus its crossing hooks."""
    elements: list[SvgElement] = []
    for spec in tie_specs(row_elements):
        a, b = idpos.get(id(spec.start)), idpos.get(id(spec.end))
        if a is not None and b is not None:
            elements.extend(tie_primitives(a, b, spec.lift, spec.multi, k, spec.level))
    notes = [element for element in row_elements if isinstance(element, NoteEl)]
    inked = [element for element in notes if id(element) in idpos]
    if not inked:
        return elements
    if carry_in:
        # Row start: a right hook at the page margin only (12 px left of the note area);
        # the reference draws no flat line here.
        first = inked[0]
        x, y = idpos[id(first)]
        lift = 16.0 + tie_obstacle(first)
        elements.append(
            hook_path(MUSIC_L - 12.0 * k, y - (lift + HOOK_RISE) * k, k, left=False)
        )
    if carry_out:
        # Row end: the rising hook belongs at the note that *opened* the crossing tie,
        # which is not the last note when the last note only closes someone else's.
        opener = open_tie_start(row_elements) or inked[-1]
        x, y = idpos.get(id(opener), idpos[id(inked[-1])])
        ay = y - (16.0 + tie_obstacle(opener) + HOOK_RISE) * k
        elements.append(hook_path(x + HOOK_ANCHOR * k, ay, k, left=True))
        if right is not None and right > x + HOOK_ANCHOR * k:
            elements.append(
                _polyline(
                    x + (HOOK_ANCHOR + 0.8) * k,
                    ay + 0.75 * k,
                    right,
                    ay + 0.75 * k,
                    TIE_LINE_STROKE,
                    k,
                    layer="tie",
                )
            )
    return elements


def row_idpos(
    grid: SystemGrid,
    measures: Sequence[Measure],
    baseline: float,
    *,
    k: float,
    temps: Sequence[TempGrid] = (),
    voice: int = 0,
) -> dict[int, tuple[float, float]]:
    """``idpos`` for one row: every note's solved position, inked or not (:2105)."""
    positions: dict[int, tuple[float, float]] = {}
    for measure, (notes, bar) in enumerate(measures):
        _coefs, onsets = measure_coefs(notes, bar)
        dy = dsb_shift(temps, voice, measure, k)
        for index, note in enumerate(notes):
            positions[id(note)] = (note_x(grid, 0, measure, onsets[index]), baseline + dy)
    return positions


def open_tie_start(elements: Sequence[object]) -> NoteEl | None:
    """Upstream ``_tie_open_start`` (:2829-2842): the note a row-ending tie began on."""
    stack: list[NoteEl] = []
    for element in elements:
        if not isinstance(element, NoteEl):
            continue
        for _ in range(element.closes):
            if stack:
                stack.pop(0)
        for _ in range(element.opens):
            stack.append(element)
    return stack[0] if stack else None


# --- duration lines and dots (:2260-2316, :2357-2362) --------------------------------


def dot_element(cx: float, cy: float, radius: float, *, layer: str) -> SvgElement:
    return SvgElement(
        tag="circle",
        source_event_index=None,
        layer=layer,
        attrs=(
            ("cx", f"{cx:.6g}"),
            ("cy", f"{cy:.6g}"),
            ("r", f"{radius:.6g}"),
            ("fill", "#1b1b1b"),
        ),
    )


def dot_elements(note: NoteEl, cx: float, nb: float, k: float) -> list[SvgElement]:
    """Octave dots and augmentation dots (:2357-2366).

    High dots stack from ``OCT_HIGH`` above the row. Low dots start **below the last
    duration line** when the note has any -- ``UL_Y + 5 + (slashes - 1) * UL_GAP`` --
    and otherwise at ``OCT_LOW``, so a low note with three flags pushes its dots down
    rather than colliding with them. Augmentation dots sit ``FUDIAN_DX`` right of the
    center at the digit's vertical middle, with the larger ``FUDIAN_R`` radius.
    """
    elements: list[SvgElement] = []
    for index in range(note.octave):
        elements.append(
            dot_element(cx, nb - (OCT_HIGH + index * OCT_STEP) * k, DOT_R * k, layer="octave")
        )
    if note.octave < 0:
        start = (
            (UL_Y + 5 + max(0, note.slashes - 1) * UL_GAP) if note.slashes else OCT_LOW
        )
        for index in range(-note.octave):
            elements.append(
                dot_element(cx, nb + (start + index * OCT_STEP) * k, DOT_R * k, layer="octave")
            )
    for index in range(note.dots):
        elements.append(
            dot_element(
                cx + (FUDIAN_DX + index * 7) * k,
                nb + FUDIAN_Y * k,
                FUDIAN_R * k,
                layer="dot",
            )
        )
    return elements


def underline_elements(
    placed: Sequence[tuple[float, NoteEl]], nb: float, onsets: Sequence[float], k: float
) -> list[SvgElement]:
    """One measure's duration lines (:2260-2316).

    Two levels of grouping, both load-bearing: a run of consecutive slurred notes is
    broken at each **beat** (``int(onset)`` changes) so the line does not cross a beat,
    and within a beat group each level ``1..max_slashes`` draws its own segments, where a
    segment covers the longest stretch whose notes still carry that many slashes. A
    segment ends 6 px past its last note -- or ``FUDIAN_DX + 4`` when that note has an
    augmentation dot, so the line runs past the dot.
    """

    def beat(index: int) -> int:
        return int(onsets[index] + 1e-9) if index < len(onsets) else 0

    elements: list[SvgElement] = []
    count = len(placed)
    i = 0
    while i < count:
        if not placed[i][1].slashes:
            i += 1
            continue
        j = i
        while j < count and placed[j][1].slashes:
            j += 1
        group = i
        while group < j:
            beat_index = beat(group)
            end = group + 1
            while end < j and beat(end) == beat_index:
                end += 1
            elements.extend(_beam_group(placed[group:end], nb, k))
            group = end
        i = j
    return elements


def _beam_group(
    placed: Sequence[tuple[float, NoteEl]], nb: float, k: float
) -> list[SvgElement]:
    """Upstream ``_draw_beam_group``: one beat group's underline levels (:2295-2316)."""
    elements: list[SvgElement] = []
    deepest = max(note.slashes for _x, note in placed)
    for level in range(1, deepest + 1):
        y = nb + (UL_Y + (level - 1) * UL_GAP) * k
        start = 0
        while start < len(placed):
            if placed[start][1].slashes < level:
                start += 1
                continue
            stop = start
            while stop < len(placed) and placed[stop][1].slashes >= level:
                stop += 1
            last = placed[stop - 1][1]
            reach = (FUDIAN_DX + 4) if last.dots else 6
            elements.append(
                _polyline(
                    placed[start][0] - 6 * k,
                    y,
                    placed[stop - 1][0] + reach * k,
                    y,
                    1.5,
                    k,
                    layer="duration",
                )
            )
            start = stop
    return elements


def repeat_dot_elements(bar: BarEl, cx: float, nb: float, k: float) -> list[SvgElement]:
    """The two circles of a repeat sign (:2531-2537).

    ``|:`` puts them 4 px right of the line, ``:|`` 5 px left, at ``nb - 6k`` and
    ``nb + 4k``. That offset is deliberately asymmetric about the row, which is what lets
    the vector census separate repeats from octave stacks: both use the octave radius
    ``DOT_R * k``, so size alone cannot tell the two features apart.
    """
    if not (bar.left_rep or bar.right_rep):
        return []
    # Both branches of :2531-2537 can fire on one bar (a `:|:` style boundary carries
    # dots on both sides), so this is a list of offsets, not a choice.
    offsets = ([4.0] if bar.left_rep else []) + ([-5.0] if bar.right_rep else [])
    return [
        dot_element(cx + offset * k, nb + dy * k, DOT_R * k, layer="repeat")
        for offset in offsets
        for dy in (-6.0, 4.0)
    ]


# Barline geometry (:2502-2536). The reference draws plain single bars with the
# `xiaojiexian` glyph (a white box plus a 1.5k black stroke), but every *other* barline is
# emitted as real lines: a double bar is a thin stroke at cx - 1k and a thick one at
# cx + 4k, `:|` adds a thick stroke at cx + 6k with its thin partner at cx + 1k, `|:`
# mirrors that with the thick stroke at cx - 6k, and `:|:` collapses to a single thin
# stroke at cx - 3k. The thick stroke is 4.0k, not the 2.4k a naive double-bar guess
# would produce -- and until this file agreed on that, no census compared barlines at all.
BAR_THICK = 4.0  # :2515,:2520,:2523
BAR_THIN = 1.5  # :2514 and the glyph's own stroke


def barline_elements(bar: BarEl, cx: float, nb: float, k: float) -> list[SvgElement]:
    """The strokes of one barline, per :2513-2536."""
    y1 = nb - BAR_UP * k
    y2 = nb + BAR_DN * k
    if bar.lines >= 2:
        strokes = [(cx - 1.0 * k, BAR_THIN), (cx + 4.0 * k, BAR_THICK)]
    elif bar.left_rep and bar.right_rep:
        strokes = [(cx - 3.0 * k, BAR_THIN)]
    elif bar.right_rep:
        strokes = [(cx + 1.0 * k, BAR_THIN), (cx + 6.0 * k, BAR_THICK)]
    elif bar.left_rep:
        strokes = [(cx - 6.0 * k, BAR_THICK), (cx - 1.0 * k, BAR_THIN)]
    else:
        strokes = [(cx, BAR_THIN)]  # the reference's glyph draws exactly this stroke
    return [
        SvgElement(
            tag="line",
            source_event_index=None,
            layer="barline",
            attrs=(
                ("x1", f"{x:.6g}"),
                ("y1", f"{y1:.6g}"),
                ("x2", f"{x:.6g}"),
                ("y2", f"{y2:.6g}"),
                ("stroke", "#1b1b1b"),
                ("stroke-width", f"{width * k:.6g}"),
                ("code", "|" * max(1, bar.lines)),
            ),
        )
        for x, width in strokes
    ]

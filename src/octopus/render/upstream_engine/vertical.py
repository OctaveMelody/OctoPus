"""Upstream vertical law (Tier B M2-5): the cluster stack of one system.

Law source: ``jianpu-spec/bin/jps2svg.py`` — clusters, ``dyn_extra``, ``sys_h`` and
``sys_bottom`` :1620-1668, the system advance ``pad``, the house clamp and the page
fallback :1669-1700, ``house_off``/``_row_headroom`` :1600-1616 and :2668-2687, and
the cluster cursor that gives every voice row and lyric row its baseline :2053-2084.

A system is a stack of **clusters** in source order (``Item.order``): one music row
plus the lyric rows printed under it. Nothing measures text: a voice row is
``VOICE_GAP`` tall, lyric rows ``LYRIC_LINE``, a hairpin above a multi-voice row adds
``DYN_PAD``, and a repeat bracket claims ``HOUSE_RESERVE`` (or clamps below the
previous system's bottom).  The tie term of ``_row_headroom`` is not ported yet
(spec §6), so a bracket over a slurred first row is the known residual.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from octopus.render.upstream_engine.constants import (
    BAR_DN,
    DYN_PAD,
    HOUSE_CLAMP,
    HOUSE_CLEAR,
    HOUSE_PAD,
    HOUSE_RESERVE,
    HOUSE_STEP,
    LYRIC_LINE,
    LYRIC_SIZE,
    NOTE_STYLES,
    OCT_HIGH,
    OCT_STEP,
    PAGE_BOTTOM_GUARD,
    SMALL,
    TEMP_DY,
    TEMP_DY_BZ,
    VOICE_GAP,
)
from octopus.render.upstream_engine.elements import BarEl, NoteEl, QLine
from octopus.render.upstream_engine.grid import SystemLayout, TempGrid, collect_temps, layout_items
from octopus.render.upstream_engine.lyrics import LyricLine
from octopus.render.upstream_engine.page import PageGeometry
from octopus.render.upstream_engine.systems import Item
from octopus.render.upstream_engine.ties import tie_specs, tie_top

UPSTREAM_NOTE_FONT = "b"
"""The one note family the R2 target implements (Owner decision 2026-12-06, D3-A).

Upstream also ships a tighter ``c`` family (with ``style_tight`` lyric leading) that the
reference CLI selects; it has no oracle evidence in this corpus, so it stays an
editor-target style rather than being half-ported here. The family table itself remains
transcribed in :mod:`.constants`, so widening this is a lookup plus new evidence.
"""


@dataclass(slots=True)
class NoteStyle:
    """Upstream ``NOTE_STYLES`` entry: voice gap, lyric lead and lyric offset."""

    vgap: float = VOICE_GAP
    lead: float = 28.0
    off: float = 44.0
    tight: bool = False

    @classmethod
    def named(cls, name: str) -> NoteStyle:
        if name != UPSTREAM_NOTE_FONT:
            raise ValueError(
                f"the upstream target supports note font {UPSTREAM_NOTE_FONT!r} only; "
                f"{name!r} is an editor-target style (decision D3-A)"
            )
        vgap, lead, off = NOTE_STYLES[name]
        return cls(vgap=vgap, lead=lead, off=off, tight=name == "c")


@dataclass(slots=True)
class PageState:
    """Upstream's page cursor: ``render()`` sets these, ``_render_system`` advances them."""

    k: float
    page_height: float
    first_base: float
    page_top: float
    y: float = 0.0
    last_bottom: float = 0.0
    page: int = 0

    def __post_init__(self) -> None:
        if not self.y:
            self.y = self.first_base


@dataclass(slots=True)
class SystemVertical:
    """One system's stack: the advance it paid and the baselines it produced."""

    item_index: int
    page: int
    new_page: bool
    pad: float
    sys_h: float
    sys_bottom: float
    house_off: float
    house_y: float | None
    voice_y: tuple[float | None, ...]
    lyric_y: tuple[tuple[float, ...], ...]
    y_before: float  # page cursor when the system started
    y_top: float  # cursor after the advance it paid
    y_after: float
    last_bottom_before: float
    last_bottom: float


@dataclass(slots=True)
class _Cluster:
    voice: int | None  # index into the system's QLines, None for a lyric-only head
    lyrics: list[LyricLine] = field(default_factory=list)


def clusters_of(
    item: Item, lyrics: Mapping[int, LyricLine]
) -> tuple[_Cluster, ...]:
    """Upstream :1622-1634: source order, a lyric before any row opens its own cluster."""
    clusters: list[_Cluster] = []
    for kind, index in item.order:
        if kind == "Q":
            clusters.append(_Cluster(index))
        elif clusters:
            line = lyrics.get(item.lyric_lines[index])
            if line is not None:
                clusters[-1].lyrics.append(line)
        else:
            line = lyrics.get(item.lyric_lines[index])
            if line is not None:
                clusters.append(_Cluster(None, [line]))
    return tuple(clusters)


def has_hairpin(line: QLine | None) -> bool:
    return line is not None and any(
        isinstance(el, NoteEl) and el.cresc for el in line.elements
    )


def row_headroom(line: QLine) -> float:
    """Upstream ``_row_headroom`` :2668-2687: how high this row's own content reaches.

    Only content that can actually beat ``HOUSE_PAD`` counts; lyrics and duration
    lines sit below the row, and small marks top out around 22px, which the
    reference does not raise a bracket for either.
    """
    top = 0.0
    for el in line.elements:
        if not isinstance(el, NoteEl):
            continue
        if el.dynamics:
            top = max(top, 26 + SMALL * 0.78)  # dynamic mark sits at baseline -26
        if el.octave > 0:
            top = max(top, OCT_HIGH + (el.octave - 1) * OCT_STEP)
        if el.cresc:
            top = max(top, 30 + el.cresc[1] * 7 + 5)
    for spec in tie_specs(line.elements):
        top = max(top, tie_top(spec.lift, spec.multi))
    return top


def _house_facts(qlines: Sequence[QLine]) -> tuple[bool, int, bool]:
    has_house = False
    has_dyn = False
    house_plus = 0
    for line in qlines:
        for el in line.elements:
            if isinstance(el, NoteEl) and el.dynamics:
                has_dyn = True
            elif isinstance(el, BarEl) and el.house_open:
                has_house = True
                house_plus = max(house_plus, el.plus)
    return has_house, house_plus, has_dyn


def _temp_up(temps: Sequence[TempGrid], voice: int, k: float) -> tuple[float, bool]:
    """Upstream ``temp_up``/``down`` (:2015-2028, :2062-2064)."""
    up = 0.0
    down = False
    for temp in temps:
        if temp.voice != voice:
            continue
        up = max(up, (TEMP_DY if temp.block.kind == "dsb" else TEMP_DY_BZ) * k)
        down = down or temp.block.kind == "dsb"
    return up, down


def layout_system(
    state: PageState,
    item: Item,
    nmeas: int,
    lyrics: Mapping[int, LyricLine],
    *,
    item_index: int = -1,
    style: NoteStyle | None = None,
) -> SystemVertical | None:
    """Advance the page cursor by one system and return its baselines.

    ``nmeas`` comes from the horizontal solve: a system with no measure returns
    before touching anything upstream (:1569), and a ``{dsb}``/``{bz}`` block past
    its end is not part of the system at all.
    """
    settings = style or NoteStyle()
    qlines = item.voices
    if nmeas == 0:
        return None
    k = state.k
    y_before = state.y
    last_bottom_before = state.last_bottom
    clusters = clusters_of(item, lyrics)
    temps = collect_temps(qlines, nmeas)
    multi_voice = len(qlines) > 1
    ly_lead = settings.lead if settings.tight else LYRIC_LINE

    dyn_extra = [
        DYN_PAD if (has_hairpin(qlines[c.voice] if c.voice is not None else None) and multi_voice)
        else 0.0
        for c in clusters
    ]
    sys_h = sum(
        (settings.vgap if c.voice is not None else 0.0)
        + (ly_lead + LYRIC_LINE * (len(c.lyrics) - 1) if c.lyrics else 0.0)
        for c in clusters
    ) * k + sum(dyn_extra) * k

    cursor = state.y
    sys_bottom = 0.0
    for cluster in clusters:
        top_of_cluster = cursor
        bottom = top_of_cluster + (BAR_DN * k if cluster.voice is not None else 0.0)
        if cluster.voice is not None:
            cursor += settings.vgap * k
        if cluster.lyrics:
            bottom = max(
                bottom,
                top_of_cluster
                + (settings.off + (len(cluster.lyrics) - 1) * LYRIC_LINE + LYRIC_SIZE * 0.5) * k,
            )
            cursor += (ly_lead + LYRIC_LINE * (len(cluster.lyrics) - 1)) * k
        sys_bottom = max(sys_bottom, bottom - state.y)

    has_house, house_plus, has_dyn = _house_facts(qlines)
    at_top = abs(state.y - state.first_base) < 0.1 or abs(state.y - state.page_top) < 0.1
    first_sys = abs(state.y - state.first_base) < 0.1
    top_dyn = first_sys and (has_dyn or bool(dyn_extra[0] if dyn_extra else 0.0))
    house_off: float = HOUSE_PAD + HOUSE_STEP * house_plus
    if has_house and qlines:
        house_off = max(house_off, row_headroom(qlines[0]) + HOUSE_CLEAR)

    pad = (HOUSE_RESERVE * k) if has_house else ((DYN_PAD * k) if top_dyn else 0.0)
    if has_house and not at_top:
        pad = max(pad, (state.last_bottom + (HOUSE_CLAMP + house_off) * k) - state.y)

    new_page = False
    if state.y + pad > state.page_height - PAGE_BOTTOM_GUARD * k:
        state.page += 1
        state.y = state.page_top
        state.last_bottom = 0.0
        at_top = True
        new_page = True
        pad = (HOUSE_RESERVE * k) if has_house else 0.0
    state.y += pad

    house_y: float | None = None
    if has_house:
        house_y = state.y - house_off * k
        if not at_top:
            house_y = max(house_y, state.last_bottom + HOUSE_CLAMP * k)

    voice_y: list[float | None] = []
    lyric_y: list[tuple[float, ...]] = []
    y_top = state.y
    cursor = state.y
    for index, cluster in enumerate(clusters):
        baselines: list[float] = []
        if cluster.voice is not None:
            up, down = _temp_up(temps, cluster.voice, k)
            if dyn_extra[index] and not (index == 0 and at_top):
                cursor += dyn_extra[index] * k
            if up:
                cursor += up
            voice_y.append(cursor)
            cursor += settings.vgap * k
            if down and not cluster.lyrics:
                cursor += TEMP_DY * k
        else:
            voice_y.append(None)
        base = voice_y[-1] if cluster.voice is not None else state.y
        down = cluster.voice is not None and _temp_up(temps, cluster.voice, k)[1]
        for offset, _line in enumerate(cluster.lyrics):
            baselines.append(
                (base if base is not None else state.y)
                + (settings.off + offset * LYRIC_LINE + (TEMP_DY if down else 0)) * k
            )
        lyric_y.append(tuple(baselines))
        if cluster.lyrics:
            cursor += (ly_lead + LYRIC_LINE * (len(cluster.lyrics) - 1)) * k
            if down:
                cursor += TEMP_DY * k

    state.last_bottom = max(state.last_bottom, state.y + sys_bottom)
    state.y = cursor
    return SystemVertical(
        item_index=item_index,
        page=state.page,
        new_page=new_page,
        pad=pad,
        sys_h=sys_h,
        sys_bottom=sys_bottom,
        house_off=house_off,
        house_y=house_y,
        voice_y=tuple(voice_y),
        lyric_y=tuple(lyric_y),
        y_before=y_before,
        y_top=y_top,
        y_after=cursor,
        last_bottom_before=last_bottom_before,
        last_bottom=state.last_bottom,
    )


def layout_score(
    items: Sequence[Item],
    *,
    geometry: PageGeometry,
    lyrics: Mapping[int, LyricLine],
    style: NoteStyle | None = None,
) -> tuple[list[SystemLayout], list[SystemVertical]]:
    """Solve a whole score: horizontal first (one ``u`` across the piece), then the stack.

    ``geometry`` comes from :mod:`.page` (paper, scale, header bottom). Upstream resets
    ``y`` to ``PAGE_TOP`` at a ``[fenye]`` but deliberately keeps the bottom clamp value,
    so only the overflow fallback inside a system clears it.
    """
    k = geometry.k
    layouts = layout_items(items, k=k, lyrics=lyrics)
    solved = {layout.item_index: layout for layout in layouts}
    state = PageState(
        k=k,
        page_height=geometry.page_height,
        first_base=geometry.first_base,
        page_top=geometry.page_top,
    )
    verticals: list[SystemVertical] = []
    for index, item in enumerate(items):
        if item.is_pagebreak:
            state.page += 1
            state.y = state.page_top
            continue
        layout = solved.get(index)
        if layout is None:
            continue
        placed = layout_system(
            state, item, layout.grid.nmeas, lyrics, item_index=index, style=style
        )
        if placed is not None:
            verticals.append(placed)
    return layouts, verticals

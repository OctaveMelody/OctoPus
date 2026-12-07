"""Upstream horizontal law: coefficient grid, justification and x placement (Tier B M2-3b).

Law source: ``jianpu-spec/bin/jps2svg.py`` — ``coef`` :1297-1331,
``Renderer._measure_coefs`` :1531-1565, the system grid of ``_render_system``
:1765-1900, the bounds :1836-1866 and the 63% justification :1931-1945.  Constants
come from :mod:`.constants`; nothing here is tuned to OctoPus's editor engine.

The whole horizontal model is these laws plus one persistent float (``UnitState.u``,
see :func:`justify`), which is why the reference needs no width measuring, no
per-system optimizer and none of the shared-grid machinery the editor engine carries.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from octopus.render.upstream_engine.constants import (
    ACC_UNIT,
    FUDIAN_UNIT,
    GRACE_UNIT,
    LYRIC_SIZE,
    MELISMA_PAD,
    MELISMA_UNIT,
    MUSIC_L,
    MUSIC_L_MV,
    MUSIC_R,
    SBF_PAD,
    SLASH_END_UNIT,
    TEMP_PAD,
    UNIT_BAR,
    UNIT_END,
    UNIT_PAI,
    UNIT_SAME_BEAM,
    UNIT_SHORT,
)
from octopus.render.upstream_engine.elements import (
    BarEl,
    NoteEl,
    QLine,
    TempBlock,
    duration,
)
from octopus.render.upstream_engine.lyrics import LyricLine, system_slot_k
from octopus.render.upstream_engine.systems import Item

MEASURE = tuple[list[NoteEl], BarEl | None]
EPS = 1e-9


@dataclass(slots=True)
class UnitState:
    """Upstream ``Renderer._unit_state``: one float carried across every system."""

    u: float | None = None


@dataclass(slots=True)
class TempGrid:
    """Upstream ``temps`` entry: a ``{dsb}``/``{bz}`` block on the system grid."""

    voice: int
    m0: int
    measures: list[MEASURE]
    coefs: list[tuple[list[float], list[float]]]
    block: TempBlock

    @property
    def count(self) -> int:
        return len(self.measures)


@dataclass(slots=True)
class SystemGrid:
    """Everything the horizontal placement of one system needs."""

    k: float
    left: float
    right: float
    nmeas: int
    lead: tuple[float, ...]
    grid: tuple[float, ...]
    gcum: tuple[tuple[tuple[float, float], ...], ...]
    sbf_measure: int | None
    sbf_pad: float
    pad_l: tuple[float, ...]
    pad_r: tuple[float, ...]
    total: float
    model: float
    available: float
    multi_voice: bool
    mstart: tuple[float, ...] = ()
    mend: tuple[float, ...] = ()
    u: float = 0.0


@dataclass(slots=True)
class _SystemFacts:
    qlines: Sequence[QLine]
    voices: list[list[MEASURE]]
    temps: list[TempGrid]
    nmeas: int
    slot_k: list[list[int]]

    @property
    def nv(self) -> int:
        return len(self.voices)

    def notes(self, vi: int, m: int) -> list[NoteEl]:
        return self.voices[vi][m][0] if m < len(self.voices[vi]) else []

    def bar(self, vi: int, m: int) -> BarEl | None:
        return self.voices[vi][m][1] if m < len(self.voices[vi]) else None

    def has_notes(self, m: int) -> bool:
        """Any note in the measure, temp blocks included (:1788-1796)."""
        if any(self.notes(vi, m) for vi in range(self.nv)):
            return True
        for temp in self.temps:
            j = m - temp.m0
            if 0 <= j < temp.count and temp.measures[j][0]:
                return True
        return False

    def hidden_only(self, vi: int, m: int) -> bool:
        """The voice's measure holds only hidden rests (``8``) (:1765-1771)."""
        notes = self.notes(vi, m)
        return bool(notes) and all(note.pitch == "8" for note in notes)

    def first_of(self, m: int) -> NoteEl | None:
        for vi in range(self.nv):
            if self.notes(vi, m):
                return self.notes(vi, m)[0]
        for temp in self.temps:
            j = m - temp.m0
            if 0 <= j < temp.count and temp.measures[j][0]:
                return temp.measures[j][0][0]
        return None

    def pai_at(self, m: int) -> str | None:
        """Temp time signature hanging on the measure's leading barline (:1801-1811)."""
        if m <= 0:
            return None
        for vi in range(self.nv):
            bar = self.bar(vi, m - 1)
            if bar is not None and bar.pai:
                return bar.pai
        return None


def coef(a: NoteEl | BarEl, b: NoteEl | BarEl, onset_a: float | None = None,
         onset_b: float | None = None) -> float:
    """Adjacency coefficient between two elements (:1297-1331)."""
    if isinstance(a, BarEl):
        return UNIT_BAR + ACC_UNIT * bool(b.acc if isinstance(b, NoteEl) else "")
    if isinstance(b, BarEl):
        return UNIT_BAR + FUDIAN_UNIT * a.dots + ACC_UNIT * bool(a.acc)
    extra = FUDIAN_UNIT if a.dots else 0.0
    extra += ACC_UNIT * (bool(a.acc) + bool(b.acc))
    if any(mark in ("shy", "xhy") for mark in a.marks):
        extra += 0.3
    same_beat = onset_a is not None and onset_b is not None and int(onset_a) == int(onset_b)
    in_tuplet = a.tup_grp is not None and a.tup_grp is b.tup_grp
    if in_tuplet or (same_beat and a.slashes > 0 and b.slashes > 0):
        return UNIT_SAME_BEAM + extra
    n_grace = sum(len(group) for group in b.grace_front)
    return UNIT_SHORT + extra + GRACE_UNIT * n_grace


def measure_coefs(notes: Sequence[NoteEl], bar: BarEl | None,
                  last: bool = False) -> tuple[list[float], list[float]]:
    """Per-measure coefficients and their onset times (:1531-1565)."""
    onsets: list[float] = []
    time = 0.0
    for note in notes:
        onsets.append(time)
        time += duration(note)
    tail = UNIT_END if last else UNIT_BAR
    if notes:
        if last:
            tail -= SLASH_END_UNIT * notes[-1].slashes
        tail += FUDIAN_UNIT * notes[-1].dots
        if notes[-1].acc:
            tail += ACC_UNIT
    coefs: list[float] = []
    for index in range(len(notes)):
        if index + 1 == len(notes):
            coefs.append(tail)
            continue
        nxt = notes[index + 1] if index + 1 < len(notes) else bar
        if nxt is None:
            coefs.append(tail)
            continue
        onset_b = onsets[index + 1] if index + 1 < len(notes) else None
        coefs.append(coef(notes[index], nxt, onsets[index], onset_b))
    if not notes:
        coefs.append(tail)
    return coefs, onsets


def voice_start_hidden(line: QLine) -> bool:
    """Upstream ``start_hidden`` (:1840-1846): the row's first notes are all ``8``."""
    for notes, _bar in line.measures:
        if notes:
            return all(note.pitch == "8" for note in notes)
    return False


def system_bounds(facts: _SystemFacts, k: float) -> tuple[float, float, bool]:
    """Left/right music edges (:1836-1866), including voice-name and first-note shifts."""
    multi_voice = facts.nv > 1 and not all(
        voice_start_hidden(facts.qlines[vi]) for vi in range(1, facts.nv)
    )
    left = (MUSIC_L_MV if multi_voice else MUSIC_L) * k
    name_w = 0.0
    if facts.nv > 1:
        for line in facts.qlines:
            if line.name:
                name_w = max(name_w, len(line.name) * LYRIC_SIZE * k)
    right = MUSIC_R * k
    first = next(
        (el for line in facts.qlines for el in line.elements if isinstance(el, NoteEl)),
        None,
    )
    if first is not None:
        if first.pitch == "8":
            left += 38 * k
        elif "zkh" in first.marks:
            left += 9 * k
    if name_w:
        left = max(left, MUSIC_L_MV * k + name_w)
    return left, right, multi_voice


def collect_temps(qlines: Sequence[QLine], nmeas: int) -> list[TempGrid]:
    """Upstream ``temps`` (:1577-1586): blocks are truncated to the system."""
    temps: list[TempGrid] = []
    for vi, line in enumerate(qlines):
        for block in line.temps:
            measures = block.measures
            if not measures or block.m0 >= nmeas:
                continue
            measures = measures[: nmeas - block.m0]
            temps.append(
                TempGrid(
                    voice=vi,
                    m0=block.m0,
                    measures=measures,
                    coefs=[measure_coefs(notes, bar) for notes, bar in measures],
                    block=block,
                )
            )
    return temps


def lead_coef(facts: _SystemFacts, m: int, lead_bar0: BarEl | None) -> float:
    """Coefficient from a measure's leading barline to its first note (:1828-1846)."""
    if m == 0:
        coefficient = 0.0
    elif not facts.has_notes(m - 1):
        coefficient = (
            UNIT_BAR if (m - 1 == 0 and lead_bar0 is not None and not lead_bar0.hide) else 0.0
        )
    else:
        coefficient = UNIT_BAR
    first = facts.first_of(m)
    if first is not None and first.acc:
        coefficient += ACC_UNIT
    if facts.pai_at(m):
        coefficient += UNIT_PAI
    return coefficient


def union_measure(facts: _SystemFacts, vcoefs: Sequence[Sequence[tuple[list[float], list[float]]]],
                  m: int) -> tuple[float, tuple[tuple[float, float], ...]]:
    """One measure of the shared grid: union onsets, first-wins coefficient (:1856-1900)."""
    srcs = [
        vcoefs[vi][m]
        for vi in range(facts.nv)
        if m < len(vcoefs[vi]) and not facts.hidden_only(vi, m)
    ]
    if not srcs:
        srcs = [vcoefs[vi][m] for vi in range(facts.nv) if m < len(vcoefs[vi])]
    for temp in facts.temps:
        j = m - temp.m0
        if 0 <= j < temp.count:
            srcs.append(temp.coefs[j])
    times = sorted({onset for _coefs, onsets in srcs for onset in onsets})
    seq: list[tuple[float, float]] = []
    acc = 0.0
    for index, onset in enumerate(times):
        nxt = times[index + 1] if index + 1 < len(times) else None
        chosen = None
        for measure_coefs_, onsets in srcs:
            for position, value in enumerate(onsets):
                if abs(value - onset) > EPS:
                    continue
                next_onset = onsets[position + 1] if position + 1 < len(onsets) else None
                if nxt is None:
                    if next_onset is None:
                        chosen = measure_coefs_[position]
                elif next_onset is not None and abs(next_onset - nxt) < EPS:
                    chosen = measure_coefs_[position]
                if chosen is not None:
                    break
            if chosen is not None:
                break
        if chosen is None:
            chosen = UNIT_BAR
        if index + 1 < len(times):
            seq.append((times[index + 1], acc + chosen))
        acc += chosen
    return acc, tuple(seq)


def system_grid(
    qlines: Sequence[QLine],
    *,
    k: float = 1.0,
    last: bool = False,
    slot_k: Sequence[Sequence[int]] | None = None,
) -> SystemGrid:
    """The shared per-system grid, its pads and the justification inputs."""
    voices = [line.measures for line in qlines]
    nmeas = max((len(v) for v in voices), default=0)
    counts = slot_k or [[] for _ in voices]
    facts = _SystemFacts(qlines=qlines, voices=voices, temps=collect_temps(qlines, nmeas),
                         nmeas=nmeas, slot_k=[list(row) for row in counts])
    vcoefs: list[list[tuple[list[float], list[float]]]] = []
    for vi, voice in enumerate(voices):
        per_measure: list[tuple[list[float], list[float]]] = []
        slot_index = 0
        for m in range(nmeas):
            notes, bar = voice[m] if m < len(voice) else ([], None)
            coefficients, onsets = measure_coefs(notes, bar, m == nmeas - 1)
            for index, note in enumerate(notes):
                if not note.is_lyric_slot:
                    continue
                extra = counts[vi][slot_index] if slot_index < len(counts[vi]) else 0
                slot_index += 1
                if extra > 1 and index < len(coefficients):
                    coefficients[index] += MELISMA_UNIT * (extra - 1) + MELISMA_PAD
            per_measure.append((coefficients, onsets))
        vcoefs.append(per_measure)

    lead_bar0 = (
        voices[0][0][1]
        if voices and voices[0] and voices[0][0][1] is not None and not facts.has_notes(0)
        else None
    )
    lead = tuple(lead_coef(facts, m, lead_bar0) for m in range(nmeas))
    grid: list[float] = []
    gcum: list[tuple[tuple[float, float], ...]] = []
    for m in range(nmeas):
        if not facts.has_notes(m):
            grid.append(0.0)
            gcum.append(())
            continue
        acc, seq = union_measure(facts, vcoefs, m)
        grid.append(lead[m] + acc)
        gcum.append(seq)

    sbf_measure: int | None = None
    for vi in range(facts.nv):
        for m in range(nmeas - 1):
            bar = facts.bar(vi, m)
            if bar is not None and bar.sbf and (sbf_measure is None or m + 1 < sbf_measure):
                sbf_measure = m + 1
    sbf_pad = SBF_PAD * k if sbf_measure is not None else 0.0

    pad_l = [0.0] * nmeas
    pad_r = [0.0] * nmeas
    for temp in facts.temps:
        if temp.block.kind != "dsb":
            continue
        end = temp.m0 + temp.count
        if end > nmeas:
            continue
        pad_l[temp.m0] = TEMP_PAD * k
        if end < nmeas:
            pad_r[end - 1] = TEMP_PAD * k

    left, right, multi_voice = system_bounds(facts, k)
    total = sum(grid) or 1.0
    return SystemGrid(
        k=k,
        left=left,
        right=right,
        nmeas=nmeas,
        lead=lead,
        grid=tuple(grid),
        gcum=tuple(gcum),
        sbf_measure=sbf_measure,
        sbf_pad=sbf_pad,
        pad_l=tuple(pad_l),
        pad_r=tuple(pad_r),
        total=total,
        model=total - (UNIT_END - UNIT_BAR if last else 0.0),
        available=right - left - sbf_pad - (sum(pad_l) + sum(pad_r)),
        multi_voice=multi_voice,
    )


def justify(system: SystemGrid, state: UnitState) -> UnitState:
    """The 63% rule (:1931-1945): justify when the row already fills 63% of the line."""
    fit_u = system.available / system.total
    current = state.u or 25.0 * system.k
    natural = system.model * current + system.sbf_pad + sum(system.pad_l) + sum(system.pad_r)
    state.u = fit_u if natural >= 0.63 * system.available else min(current, fit_u)
    return state


def place(system: SystemGrid, u: float) -> SystemGrid:
    """Measure boundaries for a solved unit width (:1949-1960)."""
    mstart: list[float] = []
    x = system.left
    for m in range(system.nmeas):
        mstart.append(x + (system.sbf_pad if system.sbf_measure is not None
                           and m > system.sbf_measure else 0.0))
        x += system.grid[m] * u + system.pad_l[m] + system.pad_r[m]
    system.u = u
    system.mstart = tuple(mstart)
    system.mend = tuple(mstart) + (x + system.sbf_pad,)
    return system


def cum_lookup(seq: Sequence[tuple[float, float]], onset: float) -> float:
    """Accumulated coefficient before ``onset`` in a grid sequence (:1849-1857)."""
    value = 0.0
    for time, acc in seq:
        if time <= onset + EPS:
            value = acc
        else:
            break
    return value


def note_x(system: SystemGrid, voice: int, measure: int, onset: float) -> float:
    """X of one note of a main voice on the solved grid (:1963-1980)."""
    x = (
        system.mstart[measure]
        + system.pad_l[measure]
        + (system.lead[measure] + cum_lookup(system.gcum[measure], onset)) * system.u
    )
    if system.sbf_measure is not None and measure == system.sbf_measure:
        x += system.sbf_pad
    return x


def temp_note_x(system: SystemGrid, temp: TempGrid, index: int, onset: float) -> float:
    """X of one note of a ``{dsb}``/``{bz}`` block: same measure starts, same time grid."""
    measure = temp.m0 + index
    return (
        system.mstart[measure]
        + system.pad_l[measure]
        + (system.lead[measure] + cum_lookup(system.gcum[measure], onset)) * system.u
    )


@dataclass(slots=True)
class SystemLayout:
    """A system's grid solved to one unit width, ready for placement."""

    item_index: int
    grid: SystemGrid
    u: float


def layout_items(
    items: Sequence[Item],
    *,
    k: float = 1.0,
    lyrics: Mapping[int, LyricLine] | None = None,
) -> list[SystemLayout]:
    """Solve every system of a page/score in order: ``u`` persists across systems.

    ``lyrics`` enables the melisma widening (§3.1); without it a slot is never
    wider than one syllable, which is exactly upstream's behaviour for a
    lyric-less row.
    """
    state = UnitState()
    layouts: list[SystemLayout] = []
    systems = [index for index, item in enumerate(items) if not item.is_pagebreak]
    for position, index in enumerate(systems):
        item = items[index]
        slot_k = system_slot_k(item, lyrics) if lyrics else None
        grid = system_grid(item.voices, k=k, last=position == len(systems) - 1, slot_k=slot_k)
        if grid.nmeas == 0:  # upstream returns before touching the unit state (:1569)
            continue
        justify(grid, state)
        place(grid, state.u or 0.0)
        layouts.append(SystemLayout(index, grid, state.u or 0.0))
    return layouts

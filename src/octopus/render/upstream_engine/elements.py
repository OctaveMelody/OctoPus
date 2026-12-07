"""Upstream element model plus the OctoPus IR adapter (Tier B M2-2).

Law source: ``jianpu-spec/bin/jps2svg.py`` — element classes :500-626,
``duration`` :1281-1290, ``merge_elements``/``apply_tuplets`` :1040-1131.
Field names mirror upstream so a residual traces back to one law.

Upstream's own tokenizer is deliberately not ported (charter: reuse the OctoPus
parse).  This module maps the normalized IR onto the upstream decomposition, so
the element stream here must match what upstream's ``parse_jps`` builds from the
same source text; ``tools.upstream_elements_census`` measures exactly that.

Deferred on purpose (later slices, spec §6): ``beat_up``/``beat_join`` and the
tie/slur ``opens``/``closes`` pairing beyond the tuplet law.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from octopus.normalization.types import MusicEvent, SystemModel, VoiceModel
from octopus.parser.ast import MusicTokenKind

REST_DIGITS = ("0", "8")  # :527 is_rest
DYNAMIC_MARKS = ("pp", "p", "mp", "mf", "f", "ff", "fff", "sf", "fp", "sfp")  # :540-545
_BAR_ALIASES = frozenset("nyzlsw")  # normalization.token_code._BARLINE_CODE_MAP


@dataclass(frozen=True, slots=True)
class Grace:
    """One grace digit of an ``[..]`` group (upstream ``parse_graces`` tuple)."""

    digit: str
    octave: int = 0
    slashes: int = 0


@dataclass(slots=True)
class TupletGroup:
    """Identity of a fitted tuplet segment (upstream ``tup_grp`` list object)."""

    notes: list[NoteEl] = field(default_factory=list)


@dataclass(slots=True)
class NoteEl:
    pitch: str | None = None  # '0'-'9', or '-' for an extension (增时线)
    octave: int = 0
    dots: int = 0
    slashes: int = 0
    acc: str | None = None
    marks: tuple[str, ...] = ()
    grace_front: tuple[tuple[Grace, ...], ...] = ()
    grace_back: tuple[tuple[Grace, ...], ...] = ()
    text: str = ""
    cresc: tuple[str, int] | None = None  # ('<'|'>', plus count) hairpin (:935-939)
    cresc_end: bool = False               # '!' ends a hairpin
    opens: int = 0
    closes: int = 0
    multi: bool = False
    tup: float = 1.0
    tup_grp: TupletGroup | None = None

    @property
    def is_rest(self) -> bool:
        return self.pitch in REST_DIGITS

    @property
    def is_hold(self) -> bool:
        return self.pitch == "-"

    @property
    def is_lyric_slot(self) -> bool:
        return self.pitch is not None and not self.is_hold

    @property
    def sung(self) -> bool:
        return self.pitch is not None

    @property
    def dynamics(self) -> tuple[str, ...]:
        return tuple(mark for mark in self.marks if mark in DYNAMIC_MARKS)

    @property
    def articulations(self) -> tuple[str, ...]:
        return tuple(mark for mark in self.marks if mark not in DYNAMIC_MARKS)


@dataclass(slots=True)
class BarEl:
    lines: int = 0
    left_rep: bool = False  # '|:'
    right_rep: bool = False  # ':|'
    hide: bool = False  # '|/' or '|*'
    hide_space: bool = False  # '|*' keeps its space
    pai: str | None = None  # temp time signature, '"p:2/4"'
    tags: list[str] = field(default_factory=list)
    house_open: bool = False
    house_close: bool = False
    house_unclosed: bool = False  # '|]/'
    house_text: str = ""
    plus: int = 0
    sbf: bool = False


Element = NoteEl | BarEl


@dataclass(slots=True)
class TempBlock:
    """``{dsb …}`` / ``{bz …}`` simultaneous block starting at measure ``m0``."""

    kind: str
    m0: int
    elements: list[Element] = field(default_factory=list)

    @property
    def measures(self) -> list[tuple[list[NoteEl], BarEl | None]]:
        # A block head/tail fragment is not a measure (`{ | 6, - }`, :611-616).
        return measures(self.elements, trim_ends=True)


@dataclass(slots=True)
class QLine:
    voice: int = 1
    name: str = ""
    source_line: int | None = None  # the ``Q`` line this row was parsed from
    elements: list[Element] = field(default_factory=list)
    temps: list[TempBlock] = field(default_factory=list)

    @property
    def measures(self) -> list[tuple[list[NoteEl], BarEl | None]]:
        return measures(self.elements)


def measures(
    elements: Sequence[Element], *, trim_ends: bool = False
) -> list[tuple[list[NoteEl], BarEl | None]]:
    """Split an element stream into ``(notes, bar_or_None)`` per measure (:573-586)."""
    result: list[tuple[list[NoteEl], BarEl | None]] = []
    notes: list[NoteEl] = []
    for el in elements:
        if isinstance(el, BarEl):
            result.append((notes, el))
            notes = []
        else:
            notes.append(el)
    if notes:
        result.append((notes, None))
    if trim_ends:
        while result and not result[0][0]:
            result.pop(0)
        while result and not result[-1][0]:
            result.pop()
    return result


def duration(el: NoteEl) -> float:
    """Beats with the quarter note as 1 (upstream ``duration``)."""
    value = 2.0 ** (-el.slashes)
    if el.dots:
        value *= 2 - 2.0 ** (-el.dots)
    return value * el.tup


_DIGIT_KINDS = {
    MusicTokenKind.NOTE,
    MusicTokenKind.REST,
    MusicTokenKind.HIDDEN_REST,
    MusicTokenKind.RHYTHM_NOTE,
}
_OPENING_KINDS = {MusicTokenKind.SPAN_START, MusicTokenKind.TUPLET_START}


def _digit(event: MusicEvent) -> str:
    if event.pitch is not None:
        return str(event.pitch)
    digits = [char for char in event.code if char.isdigit()]
    return digits[0] if digits else ""


def note_el(event: MusicEvent) -> NoteEl:
    """One duration-bearing IR event (note/rest/extension) as a ``NoteEl``."""
    pitch = "-" if event.kind is MusicTokenKind.EXTENSION else _digit(event)
    # The hairpin marks live in the source token; ``code`` is the renderer-facing
    # spelling and drops them, while upstream reads ``<``/``>``/``!`` off the token.
    token = event.raw
    return NoteEl(
        pitch=pitch,
        octave=event.octave,
        dots=event.duration_dots,
        slashes=event.duration_slashes,
        acc=event.accidental,
        marks=tuple(event.decorations),
        cresc=_hairpin(token),
        cresc_end="!" in token,
    )


def _hairpin(code: str) -> tuple[str, int] | None:
    """Upstream :935-939: ``<``/``>`` plus its ``+`` count, read off the token text."""
    for index, char in enumerate(code):
        if char in "<>":
            plus = 0
            while index + 1 + plus < len(code) and code[index + 1 + plus] == "+":
                plus += 1
            return char, plus
    return None


def bar_el(event: MusicEvent) -> BarEl:
    """Upstream ``parse_bar`` (:952-1006) over the IR's canonical token code.

    ``MusicEvent.raw`` holds the source barline spelling (``|``, ``:|``, ``|/``,
    ``|*``, …) and ``code`` adds the attached marks; OctoPus's one-letter barline
    aliases (``normalization.token_code``) are dropped so the upstream character
    law applies unchanged.  OctoPus quotes attached text with ``'`` where upstream
    uses ``"``; both are accepted here.
    """
    el = BarEl()
    token = event.raw + _code_tail(event)
    last_bracket = False
    i, n = 0, len(token)
    while i < n:
        char = token[i]
        if char == "|":
            el.lines += 1
        elif char == ":":
            if i > 0 and token[i - 1] == "|":
                el.left_rep = True
            else:
                el.right_rep = True
        elif char == "/":
            if last_bracket:
                el.house_unclosed = True
            elif el.lines == 1:
                el.hide = True
        elif char == "*":
            el.hide = True
            el.hide_space = True
        elif char == "[":
            el.house_open = True
        elif char == "]":
            el.house_close = True
            last_bracket = True
        elif char == "+":
            el.plus += 1
        elif char == "&":
            tag, next_index = _word(token, i + 1)
            if tag == "sbf":
                el.sbf = True
            elif tag:
                el.tags.append(tag)
            i = next_index - 1  # upstream :978 `i = k - 1`: the step lands past the tag
        elif char in "\"'":
            content, next_index = _quoted(token, i)
            if content.startswith("p:"):
                el.pai = content[2:]
            else:
                el.house_text = content
            i = next_index
        i += 1
    return el


def _word(token: str, start: int) -> tuple[str, int]:
    end = start
    while end < len(token) and token[end].isalpha():
        end += 1
    if end < len(token) and token[end] == "+":  # '&ds+' style tag modifiers
        end += 1
    return token[start:end], end


def _quoted(token: str, start: int) -> tuple[str, int]:
    quote = token[start]
    end = token.find(quote, start + 1)
    if end < 0:
        return token[start + 1 :], len(token)
    return token[start + 1 : end], end


_BLOCK_ANCHOR = re.compile(r"&dsb_a(?:&bz)?")
"""The brace anchor ``token_code._rendered_code`` appends to the barline in front of a
``{dsb}``/``{bz}`` block.  Upstream never sees it (its tag alphabet even stops at
the ``_``), and the block itself is already carried by :attr:`QLine.temps`."""


def _code_tail(event: MusicEvent) -> str:
    """Attached marks of a barline: its ``code`` minus the leading bar primary."""
    code = event.code
    if not code.startswith("|"):
        return ""
    tail = code[1:]
    tail = tail[1:] if tail[:1] in _BAR_ALIASES else tail
    return _BLOCK_ANCHOR.sub("", tail)


def _grace(group: MusicEvent) -> tuple[Grace, ...]:
    return tuple(
        Grace(digit=_digit(child), octave=child.octave, slashes=child.duration_slashes)
        for child in group.children
        if child.pitch is not None or child.code[:1].isdigit()
    )


def _house_marker(event: MusicEvent) -> BarEl | None:
    """Upstream ``tokenize`` :822-826: ``'['`` + ``+``/``/`` run + a quote is a *bar*.

    The IR reads the same shape as a digit-less grace group, e.g. ``6,["[9]"]``,
    while upstream makes it a zero-line house element that ends the measure.
    """
    code = event.raw
    if not code.startswith("["):
        return None
    quote = next((i for i, char in enumerate(code[1:], 1) if char not in "+/"), len(code))
    if quote >= len(code) or code[quote] not in "\"'":
        return None
    content, end = _quoted(code, quote)
    el = BarEl(house_open=True, plus=quote - 1)
    if content.startswith("p:"):
        el.pai = content[2:]
    else:
        el.house_text = content
    if "]" in code[end + 1 :]:
        el.house_close = True
    return el


def _previous_note(elements: Sequence[Element]) -> NoteEl | None:
    if elements and isinstance(elements[-1], NoteEl):
        return elements[-1]
    return None


@dataclass(slots=True)
class _RowBuilder:
    """Per-row accumulator: the upstream parse scope of one source music row."""

    elements: list[Element] = field(default_factory=list)
    temps: list[TempBlock] = field(default_factory=list)
    block: TempBlock | None = None
    opens: int = 0
    multi: bool = False
    span_opens: int = 0
    span_end: int = -1

    @property
    def sink(self) -> list[Element]:
        return self.block.elements if self.block is not None else self.elements

    def add(self, event: MusicEvent) -> None:
        kind = event.kind
        if kind is MusicTokenKind.BLOCK_START:
            if self.block is None:  # upstream reads to the first '}': no nesting
                self.block = TempBlock(
                    kind=str(event.value or ""),
                    m0=sum(isinstance(el, BarEl) for el in self.elements),
                )
                self.temps.append(self.block)
        elif kind is MusicTokenKind.BLOCK_END:
            self.block = None
        elif kind is MusicTokenKind.BARLINE:
            self._drop_openers_at_bar(event)
            self.sink.append(bar_el(event))
        elif kind in _DIGIT_KINDS or kind is MusicTokenKind.EXTENSION:
            self.sink.append(self._take_openers(note_el(event)))
        elif kind is MusicTokenKind.GRACE_GROUP:
            house = _house_marker(event)
            if house is not None:
                self.sink.append(house)
            else:
                digits = _grace(event)
                host = _previous_note(self.sink)
                if digits and host is not None:
                    if event.code.startswith("[h"):
                        host.grace_back += (digits,)
                    else:
                        host.grace_front += (digits,)
        elif kind in _OPENING_KINDS:
            self.opens += 1
            if kind is MusicTokenKind.SPAN_START:
                self.span_opens += 1
                self.span_end = event.span.end.column
            self.multi = self.multi or kind is MusicTokenKind.TUPLET_START
        elif kind is MusicTokenKind.SPAN_END:
            host = _previous_note(self.sink)
            if host is not None:
                host.closes += 1
        elif kind is MusicTokenKind.MODIFIER:
            # The IR keeps a hairpin as a mark attached to the previous note where
            # upstream reads it inside the same token: ``<``/``>`` open one and
            # ``!`` closes it.  Dot and ``+`` modifiers carry no hairpin.
            host = _previous_note(self.sink)
            if host is not None:
                hairpin = _hairpin(event.raw)
                if hairpin is not None:
                    host.cresc = hairpin
                if "!" in event.raw:
                    host.cresc_end = True
        elif kind is MusicTokenKind.DECORATION:
            host = _previous_note(self.sink)
            if host is not None:
                host.marks += tuple(event.decorations)
        elif kind is MusicTokenKind.ANNOTATION and event.value:
            host = _previous_note(self.sink)
            if host is not None:
                host.text = event.value

    def _take_openers(self, note: NoteEl) -> NoteEl:
        if self.opens:
            note.opens += self.opens
            note.multi = note.multi or self.multi
        self.opens, self.multi, self.span_opens = 0, False, 0
        return note

    def _drop_openers_at_bar(self, event: MusicEvent) -> None:
        """Upstream ``_is_bar_paren``/``_scan_bar`` (:734-762): a paren run in front of a
        barline is tokenized into bar tokens, never into note openers.  A paren that a
        space separates from the bar becomes its own zero-line element, which still ends
        a measure; the last one of a glued run merges into the bar itself.
        """
        if self.span_opens and self.span_end < event.span.start.column:
            for _ in range(self.span_opens):
                self.sink.append(BarEl())
        self.opens, self.multi, self.span_opens = 0, False, 0


def adapt_elements(
    events: Iterable[MusicEvent],
) -> tuple[list[Element], list[TempBlock]]:
    """Element stream plus ``{dsb}``/``{bz}`` blocks for one source music row."""
    builder = _RowBuilder()
    for event in events:
        builder.add(event)
    return builder.elements, builder.temps


def move_hold_span_parens(elements: Sequence[Element]) -> None:
    """Upstream ``merge_elements`` tail (:1085-1100): an extension is never a span end.

    ``5 (- -`` keeps the paren on the ``5`` rather than on the following ``-``.
    """
    notes = [el for el in elements if isinstance(el, NoteEl)]
    for index, note in enumerate(notes):
        if not note.is_hold or not (note.opens or note.closes):
            continue
        for prev in reversed(notes[:index]):
            if not prev.is_hold:
                prev.opens += note.opens
                prev.multi = prev.multi or note.multi
                prev.closes += note.closes
                note.opens = note.closes = 0
                note.multi = False
                break


def apply_tuplets(elements: Sequence[Element]) -> None:
    """Upstream ``apply_tuplets`` (:1105-1131): refit ``(y …)`` spans to a power of two.

    Barlines are skipped, so a span indexes note elements only; a span left open
    at the row end is fitted to the row's last note.
    """
    notes = [el for el in elements if isinstance(el, NoteEl)]
    stack: list[tuple[int, NoteEl]] = []
    for index, note in enumerate(notes):
        for _ in range(note.opens):
            stack.append((index, note))
        for _ in range(note.closes):
            if stack:
                start, opener = stack.pop()
                if opener.multi and index > start:
                    _fit_tuplet(notes[start : index + 1])
    while stack:
        start, opener = stack.pop()
        if opener.multi and len(notes) - 1 > start:
            _fit_tuplet(notes[start:])


def _fit_tuplet(segment: Sequence[NoteEl]) -> None:
    total = sum(duration(note) for note in segment)
    if total <= 0:
        return
    target = 1.0
    while target > total + 1e-9:
        target /= 2.0
    while target * 2 <= total + 1e-9:
        target *= 2.0
    if target >= total - 1e-9:
        return
    group = TupletGroup(list(segment))
    factor = target / total
    for note in segment:
        note.tup *= factor
        note.tup_grp = group


def adapt_rows(voice: VoiceModel) -> tuple[QLine, ...]:
    """One ``QLine`` per source music row (upstream parses each ``Q`` line alone).

    The IR keeps a voice's continuation rows in one ``VoiceModel``; upstream's
    parse scope is a single line, which is observable in two laws: an unclosed
    ``(y`` is fitted to the *row's* last note, and a ``{dsb}`` block's ``m0``
    counts the bars of its own row.  Upstream numbers an unnumbered ``Q:`` as
    voice 1 (:1200), where the IR records 0.
    """
    names = dict(voice.line_names)
    builders: dict[int, _RowBuilder] = {}
    rows: dict[int, QLine] = {}
    for event in voice.events:
        source_line = event.span.start.line
        builder = builders.get(source_line)
        if builder is None:
            builders[source_line] = builder = _RowBuilder()
            rows[source_line] = QLine(
                voice=voice.voice or 1,
                name=names.get(source_line, voice.name or ""),
                source_line=source_line,
            )
        builder.add(event)
    for source_line, builder in builders.items():
        row = rows[source_line]
        row.elements, row.temps = builder.elements, builder.temps
        for elements in [row.elements, *(block.elements for block in row.temps)]:
            move_hold_span_parens(elements)
            apply_tuplets(elements)
    return tuple(rows[line] for line in sorted(rows))


def adapt_system(system: SystemModel) -> tuple[QLine, ...]:
    return tuple(row for voice in system.voices for row in adapt_rows(voice))

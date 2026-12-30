"""Lex music and lyric bodies while preserving unknown source syntax."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import replace

from .ast import LyricToken, LyricTokenKind, MusicToken, MusicTokenKind
from .diagnostics import DiagnosticSeverity, DiagnosticSink
from .source import SourceSpan

_SPECIAL_PITCH_KINDS = {
    0: MusicTokenKind.REST,
    8: MusicTokenKind.HIDDEN_REST,
    9: MusicTokenKind.RHYTHM_NOTE,
}
_DECORATION_RE = re.compile(r"&(?P<name>(?:sby|xby|cy)\+|[A-Za-z]+(?:\s+tempo)?)")
_BARLINE_DC_RE = re.compile(r"&(?P<name>dc)\.(?=&|$)")
_EXTENSION_RE = re.compile(r"-+[!*<>+]*(?:&[A-Za-z]+)*$")
_BLOCK_NAME_RE = re.compile(r"[A-Za-z]+")
_TUPLET_START_RE = re.compile(r"\(y(?:([0-9]+):)?")
_VALID_BARLINES = frozenset({"|", "||", "|:", ":|", ":|:", "|/", "|*", "||/"})
_SINGLE_CLOSERS = {
    "]": MusicTokenKind.BRACKET_END, "}": MusicTokenKind.BLOCK_END, ")": MusicTokenKind.SPAN_END,
}
# Split a dash run before a compact ASCII note. Other atoms end at a structural mark or space.
_ATOM_RE = re.compile(r'--+(?=[0-9])|[^\s\[\]{}()"|:]+')
_MODIFIER_CHARS = frozenset("<>+!~./^,")
_MAX_GRACE_DEPTH = 64
_NOTE_SUFFIX_CHARS = frozenset(
    ("'", ",", ".", "/", "#", "$", "=", "<", ">", "+", "!", "~", "^", "\\")
)


class MusicLexer:
    def __init__(
        self,
        body: str,
        line: int,
        body_column: int,
        line_offset: int,
        diagnostics: DiagnosticSink,
        *,
        grace_depth: int = 0,
    ) -> None:
        self.body = body
        self.line = line
        self.body_column = body_column
        self.line_offset = line_offset
        self.diagnostics = diagnostics
        self.grace_depth = grace_depth
        self.index = 0
        self.tokens: list[MusicToken] = []

    def lex(self) -> tuple[MusicToken, ...]:
        while self.index < len(self.body):
            if self.body[self.index].isspace():
                self.index += 1
                continue
            start = self.index
            attached = start > 0 and not self.body[start - 1].isspace()
            char = self.body[start]
            if char == "[":
                self._lex_bracket(attached)
            elif char in _SINGLE_CLOSERS:
                self.index += 1
                self._append(_SINGLE_CLOSERS[char], start, self.index, attached=attached)
            elif char == '"':
                self._lex_annotation(attached)
            elif char == "{":
                self._lex_block_start(attached)
            elif char == "(":
                tuplet = _TUPLET_START_RE.match(self.body, start)
                if tuplet:
                    self.index = tuplet.end()
                    count = tuplet[1]
                    if count is not None and (len(count) != 1 or count not in "23456789"):
                        token = self._append(
                            MusicTokenKind.SPAN_START, start, self.index, attached=attached,
                        )
                        self._diagnose(
                            "JPS107", "A numbered tuplet needs a count from 2 to 9",
                            token.span, "Treated as an ordinary span with written durations",
                        )
                    else:
                        self._append(MusicTokenKind.TUPLET_START, start, self.index,
                                     value=count, attached=attached)
                else:
                    self.index += 1
                    self._append(MusicTokenKind.SPAN_START, start, self.index, attached=attached)
            elif char in "|:":
                self._lex_barline(attached)
            else:
                self._lex_atom(attached)

        return tuple(_apply_attached_duration_modifiers(self.tokens))

    def _lex_bracket(self, attached: bool) -> None:
        start = self.index
        previous = self.tokens[-1] if self.tokens else None
        if attached and previous and (
            previous.is_duration_bearing
            or previous.kind in {MusicTokenKind.HIDDEN_REST, MusicTokenKind.GRACE_GROUP}
        ):
            end, closed = self._balanced_end(start, "[", "]")
            self.index = end
            if self.grace_depth >= _MAX_GRACE_DEPTH:
                token = self._append(MusicTokenKind.UNKNOWN, start, end, attached=attached)
                self._diagnose(
                    "JPS108",
                    f"Grace-note nesting exceeds {_MAX_GRACE_DEPTH} groups",
                    token.span,
                    "Preserved the complete excess group as an unknown token",
                )
            else:
                value_end = end - 1 if closed else end
                child_start = start + 1
                if child_start < value_end and self.body[child_start] == "h":
                    child_start += 1
                children = MusicLexer(
                    self.body[child_start:value_end],
                    self.line,
                    self.body_column + child_start,
                    self.line_offset,
                    self.diagnostics,
                    grace_depth=self.grace_depth + 1,
                ).lex()
                self._append(
                    MusicTokenKind.GRACE_GROUP,
                    start,
                    end,
                    value=self.body[start + 1 : value_end],
                    attached=attached,
                    children=children,
                )
            if not closed:
                self._diagnose(
                    "JPS105",
                    "Unclosed attached grace-note group",
                    self._span(start, end),
                    "Consumed the remaining line as the grace-note group",
                )
            return
        self.index += 1
        self._append(MusicTokenKind.BRACKET_START, start, self.index, attached=attached)

    def _lex_annotation(self, attached: bool) -> None:
        start = self.index
        close = self.body.find('"', start + 1)
        value_end = len(self.body) if close < 0 else close
        self.index = value_end if close < 0 else close + 1
        self._append(
            MusicTokenKind.ANNOTATION,
            start,
            self.index,
            value=self.body[start + 1 : value_end],
            attached=attached,
        )
        if close < 0:
            self._diagnose(
                "JPS106",
                "Unclosed quoted annotation",
                self._span(start, self.index),
                "Consumed the remaining line as annotation text",
            )

    def _lex_block_start(self, attached: bool) -> None:
        start = self.index
        self.index += 1
        match = _BLOCK_NAME_RE.match(self.body, self.index)
        if match:
            self.index = match.end()
            value = match.group(0)
        else:
            value = None
        self._append(
            MusicTokenKind.BLOCK_START,
            start,
            self.index,
            value=value,
            attached=attached,
        )
        if value not in {None, "bz", "dsb"}:
            self._diagnose(
                "JPS202",
                f"Unknown temporary voice block type: {value}",
                self._span(start, self.index),
                "Preserved the block name",
                DiagnosticSeverity.INFO,
            )

    def _lex_barline(self, attached: bool) -> None:
        start = self.index
        while self.index < len(self.body) and self.body[self.index] in "|:/*":
            self.index += 1
        if self.body[start : self.index] in _VALID_BARLINES:
            self._append(MusicTokenKind.BARLINE, start, self.index, attached=attached)
        else:
            self._append_unknown(start, self.index, attached)

    def _lex_atom(self, attached: bool) -> None:
        start = self.index
        pitch_index = start + 1 if self.body[start] in "#$=" else start
        if pitch_index < len(self.body) and self.body[pitch_index].isdigit():
            self._lex_note(pitch_index, attached)
            return

        match = _ATOM_RE.match(self.body, start)
        assert match is not None  # lex() dispatches whitespace and structural marks separately.
        self.index = match.end()
        raw = self.body[start : self.index]
        if raw.endswith("&a"):
            tempo = re.match(r"\s+tempo\b", self.body[self.index :])
            if tempo:
                self.index += tempo.end()
                raw = self.body[start : self.index]
        self._append_atom(raw, start, self.index, attached)

    def _lex_note(self, pitch_index: int, attached: bool) -> None:
        start = self.index
        self.index = pitch_index + 1
        decorations: list[str] = []
        while self.index < len(self.body):
            char = self.body[self.index]
            if char in _NOTE_SUFFIX_CHARS:
                self.index += 1
            elif char == "&" and (mark := _DECORATION_RE.match(self.body, self.index)):
                decorations.append(mark["name"])
                self.index = mark.end()
            else:
                break

        suffix = self.body[pitch_index + 1 : self.index]
        postfix = "".join(char for char in suffix if char in "#$=")
        accidental = self.body[start:pitch_index] + postfix
        digit = self.body[pitch_index]
        if not digit.isascii() or len(accidental) > 1:
            self._append_unknown(start, self.index, attached)
            return

        pitch = int(digit)
        token = MusicToken(
            kind=_SPECIAL_PITCH_KINDS.get(pitch, MusicTokenKind.NOTE),
            raw=self.body[start:self.index],
            span=self._span(start, self.index),
            pitch=pitch,
            accidental=accidental or None,
            octave=suffix.count("'") - suffix.count(","),
            duration_slashes=suffix.count("/"),
            duration_dots=suffix.count("."),
            dotted="." in suffix,
            decorations=tuple(decorations),
            attached_to_previous=attached,
        )
        self.tokens.append(token)

    def _append_atom(self, raw: str, start: int, end: int, attached: bool) -> None:
        if raw.startswith("&"):
            decoration_matches = []
            decoration_end = 0
            # The period belongs to the barline sign, also when another mark follows.
            if (
                attached
                and self.tokens
                and self.tokens[-1].kind == MusicTokenKind.BARLINE
                and (dc := _BARLINE_DC_RE.match(raw))
            ):
                decoration_matches.append(dc)
                decoration_end = dc.end()
            while (match := _DECORATION_RE.match(raw, decoration_end)) is not None:
                decoration_matches.append(match)
                decoration_end = match.end()
            if decoration_matches:
                trailing = raw[decoration_end:]
                compact_note = bool(trailing and trailing[0] in "0123456789")
                if compact_note or all(char in _MODIFIER_CHARS for char in trailing):
                    for match in decoration_matches:
                        value = match.group("name")
                        self._append(
                            MusicTokenKind.DECORATION,
                            start + match.start(),
                            start + match.end(),
                            value=value,
                            decorations=(value,),
                            attached=attached,
                        )
                        attached = True
                    if compact_note:
                        # The main lexer handles the compact notes after the marks.
                        self.index = start + decoration_end
                    elif trailing:
                        self._append(
                            MusicTokenKind.MODIFIER,
                            start + decoration_end,
                            end,
                            attached=True,
                        )
                    return
        if _EXTENSION_RE.fullmatch(raw):
            kind = MusicTokenKind.EXTENSION
            # Only plain dash runs, optionally ending in &f, expand into separate events.
            dashes = raw.removesuffix("&f")
            if len(dashes) > 1 and not dashes.strip("-"):
                for offset in range(start, start + len(dashes) - 1):
                    self._append(MusicTokenKind.EXTENSION, offset, offset + 1, attached=attached)
                    attached = True
                start += len(dashes) - 1
        else:
            if raw[0] not in _MODIFIER_CHARS or (
                decorations := _modifier_decorations(raw)
            ) is None:
                self._append_unknown(start, end, attached)
                return
            self._append(
                MusicTokenKind.MODIFIER, start, end, decorations=decorations, attached=attached,
            )
            return
        decorations = tuple(match["name"] for match in _DECORATION_RE.finditer(raw))
        self._append(kind, start, end, decorations=decorations, attached=attached)


    def _append_unknown(self, start: int, end: int, attached: bool) -> None:
        token = self._append(MusicTokenKind.UNKNOWN, start, end, attached=attached)
        self._diagnose(
            "JPS201",
            "Unknown music token",
            token.span,
            "Preserved verbatim as an unknown token",
            DiagnosticSeverity.INFO,
        )

    def _balanced_end(self, start: int, opening: str, closing: str) -> tuple[int, bool]:
        depth = 0
        quote = False
        index = start
        while index < len(self.body):
            char = self.body[index]
            if char == '"':
                quote = not quote
            elif not quote:
                if char == opening:
                    depth += 1
                elif char == closing:
                    depth -= 1
                    if depth == 0:
                        return index + 1, True
            index += 1
        return len(self.body), False

    def _append(
        self,
        kind: MusicTokenKind,
        start: int,
        end: int,
        *,
        value: str | None = None,
        decorations: tuple[str, ...] = (),
        attached: bool = False,
        children: tuple[MusicToken, ...] = (),
    ) -> MusicToken:
        token = MusicToken(
            kind=kind,
            raw=self.body[start:end],
            span=self._span(start, end),
            value=value,
            decorations=decorations,
            attached_to_previous=attached,
            children=children,
        )
        self.tokens.append(token)
        return token

    def _span(self, start: int, end: int) -> SourceSpan:
        return SourceSpan.on_line(
            self.line,
            self.body_column + start,
            self.body_column + end,
            self.line_offset,
        )

    def _diagnose(
        self,
        code: str,
        message: str,
        span: SourceSpan,
        recovery: str,
        severity: DiagnosticSeverity = DiagnosticSeverity.WARNING,
    ) -> None:
        start = span.start.column - self.body_column
        end = span.end.column - self.body_column
        self.diagnostics.add(code, message, severity, span, self.body[start:end], recovery)


def _modifier_decorations(raw: str) -> tuple[str, ...] | None:
    """Read every modifier and decoration in an atom, rejecting gaps."""
    decorations: list[str] = []
    index = 0
    while index < len(raw):
        if raw[index] in _MODIFIER_CHARS:
            index += 1
        elif (match := _DECORATION_RE.match(raw, index)) is not None:
            decorations.append(match["name"])
            index = match.end()
        else:
            return None
    return tuple(decorations)


def lex_music(
    body: str,
    line: int,
    body_column: int,
    line_offset: int,
    diagnostics: DiagnosticSink,
) -> tuple[MusicToken, ...]:
    return MusicLexer(body, line, body_column, line_offset, diagnostics).lex()


def _apply_attached_duration_modifiers(tokens: list[MusicToken]) -> list[MusicToken]:
    result = list(tokens)
    host: int | None = None
    for index, token in enumerate(tokens):
        if token.is_duration_bearing:
            host = index
        elif not token.attached_to_previous:
            host = None
        elif token.kind == MusicTokenKind.MODIFIER and host is not None:
            slashes = token.raw.count("/")
            dots = token.raw.count(".")
            if slashes or dots:
                target = result[host]
                result[host] = replace(
                    target,
                    duration_slashes=target.duration_slashes + slashes,
                    duration_dots=target.duration_dots + dots,
                    dotted=target.dotted or dots > 0,
                )
    return result


def _is_cjk(char: str) -> bool:
    value = ord(char)
    return 0x3400 <= value <= 0x4DBF or 0x4E00 <= value <= 0x9FFF or 0xF900 <= value <= 0xFAFF


_LYRIC_CONTROLS = {
    "@": LyricTokenKind.SKIP, "~": LyricTokenKind.EXTEND, "/": LyricTokenKind.SEPARATOR,
}


def lex_lyrics(
    body: str,
    line: int,
    body_column: int,
    line_offset: int,
    diagnostics: DiagnosticSink,
) -> tuple[LyricToken, ...]:
    tokens: list[LyricToken] = []
    index = 0

    def span(start: int, end: int) -> SourceSpan:
        return SourceSpan.on_line(line, body_column + start, body_column + end, line_offset)

    while index < len(body):
        start = index
        char = body[index]
        index += 1
        if char.isspace() and char != "\u3000":
            continue
        if char == '"':
            close = body.find('"', start + 1)
            index = len(body) if close < 0 else close + 1
            if close < 0:
                diagnostics.add(
                    "JPS301",
                    "Unclosed lyric annotation",
                    DiagnosticSeverity.WARNING,
                    span(start, index),
                    body[start:index],
                    "Consumed the remaining line as annotation text",
                )
            kind = LyricTokenKind.ANNOTATION
        elif char in _LYRIC_CONTROLS:
            kind = _LYRIC_CONTROLS[char]
        elif _is_cjk(char):
            kind = LyricTokenKind.TEXT
        elif unicodedata.category(char).startswith("P"):
            kind = LyricTokenKind.PUNCTUATION
            if char in {"-", "‐", "‑"} and tokens and tokens[-1].kind == LyricTokenKind.TEXT:
                previous = tokens[-1]
                if previous.span.end.offset == line_offset + body_column + start - 1:
                    tokens[-1] = LyricToken(
                        previous.kind,
                        previous.raw + char,
                        SourceSpan(previous.span.start, span(start, index).end),
                    )
                    continue
        else:
            kind = LyricTokenKind.TEXT
            while index < len(body):
                candidate = body[index]
                if (
                    (candidate.isspace() and candidate != "\u3000")
                    or candidate in '"@~/'
                    or _is_cjk(candidate)
                    or unicodedata.category(candidate).startswith("P")
                ):
                    break
                index += 1
        tokens.append(LyricToken(kind, body[start:index], span(start, index)))
    return tuple(tokens)

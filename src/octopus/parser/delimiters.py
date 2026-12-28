"""Shared delimiter pairing rules for parsed music-token streams."""

from __future__ import annotations

from dataclasses import dataclass

from .ast import MusicToken, MusicTokenKind

CLOSER_FOR_OPENER = {
    MusicTokenKind.SPAN_START: MusicTokenKind.SPAN_END,
    MusicTokenKind.TUPLET_START: MusicTokenKind.SPAN_END,
    MusicTokenKind.BLOCK_START: MusicTokenKind.BLOCK_END,
    MusicTokenKind.BRACKET_START: MusicTokenKind.BRACKET_END,
}
OPENING_KINDS = CLOSER_FOR_OPENER.keys()
_FAMILY_BY_CLOSER = {
    MusicTokenKind.SPAN_END: "span",
    MusicTokenKind.BLOCK_END: "block",
    MusicTokenKind.BRACKET_END: "bracket",
}
DELIMITER_CLOSERS = _FAMILY_BY_CLOSER.keys()
SPAN_KINDS = frozenset(
    kind for kind, close in CLOSER_FOR_OPENER.items() if close == MusicTokenKind.SPAN_END
)


@dataclass(frozen=True, slots=True)
class DelimiterPair:
    opener_index: int
    enclosing_span_index: int | None


@dataclass(frozen=True, slots=True)
class DelimiterScan:
    pairs_by_closer: dict[int, DelimiterPair]
    unmatched_openers: tuple[int, ...]


def delimiter_family(kind: MusicTokenKind) -> str:
    return _FAMILY_BY_CLOSER[CLOSER_FOR_OPENER.get(kind, kind)]


def scan_delimiters(
    tokens: tuple[MusicToken, ...], *, include_enclosing_spans: bool = False
) -> DelimiterScan:
    """Pair mixed delimiter streams, discarding incompatible openers as before."""
    stack: list[int] = []
    pairs_by_closer: dict[int, DelimiterPair] = {}
    for closer_index, token in enumerate(tokens):
        if token.kind in OPENING_KINDS:
            stack.append(closer_index)
            continue
        if token.kind not in DELIMITER_CLOSERS:
            continue
        while stack and CLOSER_FOR_OPENER[tokens[stack[-1]].kind] != token.kind:
            stack.pop()
        if not stack:
            continue
        opener_index = stack.pop()
        enclosing_span = None
        if include_enclosing_spans and tokens[opener_index].kind == MusicTokenKind.SPAN_START:
            enclosing_span = next(
                (
                    index
                    for index in reversed(stack)
                    if tokens[index].kind in SPAN_KINDS
                ),
                None,
            )
        pairs_by_closer[closer_index] = DelimiterPair(
            opener_index, enclosing_span
        )
    return DelimiterScan(pairs_by_closer, tuple(stack))

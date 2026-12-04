"""Match span openers and classify same-pitch ties and silent closing notes."""

from __future__ import annotations

from bisect import bisect_left

from octopus.parser.ast import (
    MusicToken,
    MusicTokenKind,
)
from octopus.parser.delimiters import DELIMITER_CLOSERS, OPENING_KINDS, SPAN_KINDS, DelimiterScan


def _audio_text(
    tokens: tuple[MusicToken, ...],
    token_index: int,
    tie_closers: set[int],
) -> str | None:
    token = tokens[token_index]
    if token.kind in {MusicTokenKind.BARLINE, MusicTokenKind.EXTENSION, MusicTokenKind.HIDDEN_REST}:
        return ""
    if token.pitch is None or not token.is_duration_bearing:
        return None
    for index in range(token_index + 1, len(tokens)):
        following = tokens[index]
        if not following.attached_to_previous or following.is_duration_bearing:
            break
        if following.kind in DELIMITER_CLOSERS:
            if index in tie_closers:
                return "0"
            break
    suffix = "'" * max(token.octave, 0) + "," * max(-token.octave, 0)
    return f"{token.pitch}{suffix}"


def _previous_musical_token_with_index(
    tokens: tuple[MusicToken, ...],
    start_index: int,
) -> tuple[int, MusicToken] | None:
    for index in range(start_index - 1, -1, -1):
        current = tokens[index]
        if current.is_duration_bearing:
            return index, current
    return None


def _tie_closers(tokens: tuple[MusicToken, ...], delimiters: DelimiterScan) -> set[int]:
    """Classify each matched closer once for construct kind and closing-note audio."""
    ties: set[int] = set()
    if not delimiters.pairs_by_closer:
        return ties
    notes = [index for index, token in enumerate(tokens) if token.is_duration_bearing]
    for closer, pair in delimiters.pairs_by_closer.items():
        first = bisect_left(notes, pair.opener_index)
        last = bisect_left(notes, closer) - 1
        if last < first or last == 0:
            continue
        previous_index = notes[last - 1]
        closing_note = tokens[notes[last]]
        if not _same_tie_note(tokens[previous_index], closing_note):
            continue
        opening_note = tokens[notes[first]]
        if opening_note is closing_note:
            if _note_has_opening_span(tokens, previous_index):
                ties.add(closer)
        elif _same_tie_note(opening_note, closing_note):
            ties.add(closer)
    return ties


def _note_has_opening_span(tokens: tuple[MusicToken, ...], token_index: int) -> bool:
    scan = token_index - 1
    while scan >= 0 and tokens[scan].kind in OPENING_KINDS:
        if tokens[scan].kind in SPAN_KINDS:
            return True
        scan -= 1
    return False


def _same_tie_note(left: MusicToken, right: MusicToken) -> bool:
    return (
        left.kind == right.kind
        and left.pitch == right.pitch
        and left.octave == right.octave
    )

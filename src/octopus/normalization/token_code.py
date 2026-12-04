"""Assemble renderer-facing token codes without changing source tokens."""

from __future__ import annotations

from octopus.normalization import brackets as model_brackets
from octopus.parser.ast import (
    MusicToken,
    MusicTokenKind,
)
from octopus.parser.delimiters import OPENING_KINDS

_BARLINE_CODE_MAP = {
    "|/": "|n",
    "|:": "|z",
    ":|": "|y",
    ":|:": "|l",
    "||": "|j",
    "||/": "|s",
    "|*": "|w",
}

_SUFFIX_KINDS = {
    MusicTokenKind.SPAN_END, MusicTokenKind.BRACKET_END,
    MusicTokenKind.MODIFIER, MusicTokenKind.DECORATION,
}
_BAR_SUFFIX_KINDS = {MusicTokenKind.BRACKET_START, MusicTokenKind.ANNOTATION}
_BLOCK_PREFIX_KINDS = _SUFFIX_KINDS | _BAR_SUFFIX_KINDS | {MusicTokenKind.BLOCK_END}


def _rendered_code(tokens: tuple[MusicToken, ...], token_index: int) -> str:
    token = tokens[token_index]
    code = _code_fragment(token, _first_attached_token(tokens, token_index))
    if not model_brackets.is_visible_music_token(token):
        return code

    start = token_index
    while start > 0 and tokens[start - 1].kind in OPENING_KINDS:
        start -= 1
    openers = "".join(
        _code_fragment(opener) for opener in tokens[start:token_index]
        if opener.kind != MusicTokenKind.BLOCK_START
    )
    is_bar = token.kind == MusicTokenKind.BARLINE
    if openers:
        if is_bar and token.raw == "|*":
            code = f"|{openers}*"
        else:
            pitch_end = next((i + 1 for i, ch in enumerate(code) if ch.isdigit()), len(code))
            code = code[:pitch_end] + openers + code[pitch_end:]

    for index in range(token_index + 1, len(tokens)):
        mark = tokens[index]
        if not mark.attached_to_previous:
            break
        if mark.kind in {MusicTokenKind.GRACE_GROUP, MusicTokenKind.BLOCK_END}:
            continue
        if mark.kind == MusicTokenKind.ANNOTATION and not is_bar:
            continue
        if mark.kind not in _SUFFIX_KINDS and not (is_bar and mark.kind in _BAR_SUFFIX_KINDS):
            break
        code += _code_fragment(mark)

    if is_bar and "&dsb_a" not in code:
        block = _following_block_opener(tokens, token_index)
        if block is not None:
            code += "&dsb_a&bz" if block.value == "bz" else "&dsb_a"
    return code


def _code_fragment(
    token: MusicToken,
    attached_next: MusicToken | None = None,
) -> str:
    if token.kind == MusicTokenKind.BARLINE:
        if token.raw == "|/" and attached_next and attached_next.kind == MusicTokenKind.BRACKET_END:
            return "|j"
        return _BARLINE_CODE_MAP.get(token.raw, token.raw)
    if token.kind == MusicTokenKind.TUPLET_START:
        return token.raw if token.value is not None else "(ys"
    if model_brackets.is_visible_music_token(token) or token.kind == MusicTokenKind.MODIFIER:
        return token.raw.replace("<", "").replace(">", "")
    if token.kind == MusicTokenKind.ANNOTATION and len(token.raw) >= 2:
        if token.raw.startswith('"') and token.raw.endswith('"'):
            return f"'{token.raw[1:-1]}'"
    return token.raw


def _first_attached_token(
    tokens: tuple[MusicToken, ...],
    token_index: int,
) -> MusicToken | None:
    next_index = token_index + 1
    if next_index < len(tokens) and tokens[next_index].attached_to_previous:
        return tokens[next_index]
    return None


def _following_block_opener(
    tokens: tuple[MusicToken, ...],
    token_index: int,
) -> MusicToken | None:
    scan = token_index + 1
    skipped_attached = False
    while scan < len(tokens):
        token = tokens[scan]
        if token.kind == MusicTokenKind.BLOCK_START and token.value in {None, "bz", "dsb"}:
            return token
        if token.attached_to_previous and token.kind in _BLOCK_PREFIX_KINDS:
            skipped_attached = True
            scan += 1
            continue
        if skipped_attached and token.kind in {
            MusicTokenKind.ANNOTATION,
            MusicTokenKind.DECORATION,
        }:
            scan += 1
            continue
        return None
    return None

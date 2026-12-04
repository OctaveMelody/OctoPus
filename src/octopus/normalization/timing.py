"""Derive exact durations, time attributes, and nested tuplet multipliers."""

from __future__ import annotations

from fractions import Fraction

from octopus.normalization.source import fraction_to_text as _fraction_to_text
from octopus.normalization.types import DurationValue
from octopus.parser.ast import (
    MusicToken,
    MusicTokenKind,
)
from octopus.parser.delimiters import SPAN_KINDS

_TUPLET_NORMAL_UNITS = {"2": 3, "3": 2, "4": 3, "5": 4, "6": 4, "7": 4, "8": 6, "9": 8}


def _music_duration(
    token: MusicToken,
    tuplet_multiplier: Fraction = Fraction(1, 1),
) -> DurationValue | None:
    if token.kind == MusicTokenKind.EXTENSION and tuplet_multiplier != 1:
        duration = max(token.raw.count("-"), 1) * tuplet_multiplier
        return DurationValue(duration.numerator, duration.denominator, _fraction_to_text(duration))
    if not token.is_duration_bearing:
        return None
    duration = Fraction(
        2 ** (token.duration_dots + 1) - 1,
        2 ** (token.duration_slashes + token.duration_dots),
    )
    duration *= tuplet_multiplier
    return DurationValue(duration.numerator, duration.denominator, _fraction_to_text(duration))


def _time_text(token: MusicToken, duration: DurationValue | None) -> str | None:
    if duration is not None:
        return duration.text
    if token.kind in {MusicTokenKind.HIDDEN_REST, MusicTokenKind.BARLINE}:
        return "0"
    if token.kind == MusicTokenKind.EXTENSION:
        return str(max(token.raw.count("-"), 1))
    return None


def _flat_tuplet_duration_overrides(
    tokens: tuple[MusicToken, ...],
) -> dict[int, DurationValue]:
    overrides: dict[int, DurationValue] = {}
    nesting_depth = 0
    block_depth = 0
    for token_index, token in enumerate(tokens):
        if (
            token.kind == MusicTokenKind.TUPLET_START
            and token.value is None
            and nesting_depth == 0
            and block_depth == 0
        ):
            overrides.update(_flat_tuplet_duration_overrides_at(tokens, token_index))
        if token.kind in {MusicTokenKind.TUPLET_START, MusicTokenKind.SPAN_START}:
            nesting_depth += 1
        elif token.kind == MusicTokenKind.SPAN_END:
            nesting_depth = max(nesting_depth - 1, 0)
        elif token.kind == MusicTokenKind.BLOCK_START:
            block_depth += 1
        elif token.kind == MusicTokenKind.BLOCK_END:
            block_depth = max(block_depth - 1, 0)
    return overrides


def _flat_tuplet_duration_overrides_at(
    tokens: tuple[MusicToken, ...],
    opener_index: int,
) -> dict[int, DurationValue]:
    note_index = opener_index + 1
    if note_index >= len(tokens) or not _ordinary_flat_tuplet_note(tokens[note_index]):
        return {}

    index = note_index + 1
    while index < len(tokens) and _flat_tuplet_dash(tokens[index]):
        index += 1
        if tokens[index - 1].decorations:
            break  # Only the final dash may carry a dynamic.
    dash_count = index - note_index - 1
    if (
        not 1 <= dash_count <= 3 or index == len(tokens)
        or tokens[index].kind != MusicTokenKind.SPAN_END
    ):
        return {}
    factor = Fraction(dash_count, dash_count + 1)
    duration = DurationValue(factor.numerator, factor.denominator, format(float(factor), ".2f"))
    return dict.fromkeys(range(note_index, index), duration)


def _ordinary_flat_tuplet_note(token: MusicToken) -> bool:
    return (
        token.kind == MusicTokenKind.NOTE
        and token.pitch is not None
        and 1 <= token.pitch <= 7
        and token.accidental is None
        and token.octave == 0
        and token.duration_slashes == 0
        and token.duration_dots == 0
        and not token.dotted
        and not token.decorations
        and token.raw == str(token.pitch)
    )


def _flat_tuplet_dash(token: MusicToken) -> bool:
    return (
        token.kind == MusicTokenKind.EXTENSION
        and token.duration_slashes == 0
        and token.duration_dots == 0
        and not token.dotted
        and (
            token.raw == "-" and not token.decorations
            or token.raw == "-&f" and token.decorations == ("f",)
        )
    )


def _tuplet_multipliers(tokens: tuple[MusicToken, ...]) -> list[Fraction]:
    # Each duration-bearing note describes only its innermost written group.
    openers: list[int] = []
    closed: set[int] = set()
    all_double_slash: dict[int, bool] = {}
    for index, token in enumerate(tokens):
        if token.kind in SPAN_KINDS:
            openers.append(index)
        elif token.kind == MusicTokenKind.SPAN_END and openers:
            closed.add(openers.pop())
        elif openers and token.is_duration_bearing:
            owner = openers[-1]
            all_double_slash[owner] = (
                all_double_slash.get(owner, True) and token.duration_slashes == 2
            )

    multipliers: list[Fraction] = []
    opener_stack: list[tuple[Fraction, Fraction]] = []
    note_multiplier = extension_multiplier = Fraction(1)
    for token_index, token in enumerate(tokens):
        if token.kind == MusicTokenKind.TUPLET_START:
            opener_stack.append((note_multiplier, extension_multiplier))
            if token.value is not None:
                if token_index in closed:
                    factor = Fraction(_TUPLET_NORMAL_UNITS[token.value], int(token.value))
                    note_multiplier *= factor
                    extension_multiplier *= factor
            elif not all_double_slash.get(token_index, False):
                note_multiplier *= Fraction(2, 3)
            multipliers.append(Fraction(1, 1))
            continue
        if token.kind == MusicTokenKind.SPAN_START:
            opener_stack.append((note_multiplier, extension_multiplier))
            multipliers.append(Fraction(1, 1))
            continue
        multipliers.append(
            extension_multiplier if token.kind == MusicTokenKind.EXTENSION else note_multiplier
        )
        if token.kind == MusicTokenKind.SPAN_END and opener_stack:
            note_multiplier, extension_multiplier = opener_stack.pop()
    return multipliers

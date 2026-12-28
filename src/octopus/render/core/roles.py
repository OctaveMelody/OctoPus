"""Construct ownership shared by spacing, hidden voices and SVG playback."""

from __future__ import annotations

from octopus.normalization.types import MusicEvent
from octopus.parser.ast import MusicTokenKind


def construct_ids_for_role(event: MusicEvent, kind: str, role: str) -> set[str]:
    return {
        value.rsplit(":", 1)[0]
        for value in event.construct_roles
        if f":{kind}:" in value and value.endswith(f":{role}")
    }


def has_construct_role(event: MusicEvent, kind: str, role: str) -> bool:
    return any(f":{kind}:" in part and part.endswith(f":{role}") for part in event.construct_roles)


def hidden_slur_opener(rest: MusicEvent, note: MusicEvent) -> bool:
    """Recognize a silent slur start before its first printed note."""
    return (
        rest.kind == MusicTokenKind.HIDDEN_REST and rest.code.startswith("8")
        and note.kind == MusicTokenKind.NOTE
        and (has_construct_role(rest, "slur", "start")
             or has_construct_role(note, "slur", "start") or "(" in note.code)
    )

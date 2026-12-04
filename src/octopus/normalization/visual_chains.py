"""Topology-based visual endpoint resolution for normalized constructs."""

from __future__ import annotations

from dataclasses import replace

from octopus.normalization import brackets as model_brackets
from octopus.normalization.types import (
    MusicEvent,
    SemanticConstruct,
    SingletonParenthesisProvenance,
)
from octopus.parser.ast import MusicToken, MusicTokenKind


def _attach_singleton_provenance(
    constructs: list[SemanticConstruct],
    discarded_singletons: list[SingletonParenthesisProvenance],
) -> list[SemanticConstruct]:
    """Attach discarded singleton spans to their nearest enclosing slur/tie."""

    if not discarded_singletons:
        return constructs
    parents = [
        construct
        for construct in constructs
        if construct.kind in {"tie", "slur"} and not construct.visual_only
    ]
    if not parents:
        return constructs
    provenance_by_id: dict[str, list[SingletonParenthesisProvenance]] = {}
    for singleton in discarded_singletons:
        parent = _nearest_parent(parents, singleton)
        if parent is not None:
            provenance_by_id.setdefault(parent.construct_id, []).append(singleton)
    return [
        replace(
            construct,
            singleton_parenthesis_provenance=tuple(
                provenance_by_id.get(construct.construct_id, ())
            ),
        )
        for construct in constructs
    ]


def _visible_event_indices(
    tokens: tuple[MusicToken, ...],
    token_to_event_index: dict[int, int],
    start_index: int,
    end_index: int,
) -> list[int]:
    result: list[int] = []
    for token_index in range(start_index, min(end_index + 1, len(tokens))):
        if model_brackets.is_visible_music_token(tokens[token_index]):
            event_index = token_to_event_index.get(token_index)
            if event_index is not None:
                result.append(event_index)
    return result


def _first_visible_event_index(
    tokens: tuple[MusicToken, ...],
    token_to_event_index: dict[int, int],
    start_index: int,
    end_index: int,
) -> int | None:
    indices = _visible_event_indices(tokens, token_to_event_index, start_index, end_index)
    return indices[0] if indices else None


def _previous_visible_event_index(
    tokens: tuple[MusicToken, ...],
    token_to_event_index: dict[int, int],
    start_index: int,
) -> int | None:
    for token_index in range(min(start_index - 1, len(tokens) - 1), -1, -1):
        if model_brackets.is_visible_music_token(tokens[token_index]):
            return token_to_event_index.get(token_index)
    return None


def resolve_visual_chain_endpoints(
    events: list[MusicEvent],
    constructs: list[SemanticConstruct],
) -> list[SemanticConstruct]:
    """Resolve the drawn segment for a nested tie-chain parent.

    Parentheses can carry a complete logical tie while also containing small
    attached tie spans that identify adjacent visual links. The parent retains
    complete event coverage and roles, but its final drawn segment starts at
    the last direct child endpoint when that child is the immediately
    preceding musical event. This is derived from construct containment and
    normalized event topology, never source spelling.
    """

    spans = [
        item for item in constructs
        if item.kind in {"slur", "tie"}
        and item.start_event_index is not None and item.end_event_index is not None
    ]
    if not spans:
        return constructs
    logical_spans = [span for span in spans if not span.visual_only]
    last_child_end: dict[str, int] = {}
    for child in spans:
        if child.visual_only and child.end_event_index is not None:
            parent = _nearest_parent(logical_spans, child)
            if parent is not None:
                key = parent.construct_id
                end = child.end_event_index
                last_child_end[key] = max(last_child_end.get(key, end), end)

    # A tie may start its final drawn link at the immediately preceding musical event.
    previous_note: dict[int, int | None] = {}
    if last_child_end:
        musical_indices = {
            event.index for event in events
            if event.kind in {MusicTokenKind.NOTE, MusicTokenKind.REST, MusicTokenKind.RHYTHM_NOTE}
        }
        preceding = None
        for index in sorted({event.index for event in events}):
            previous_note[index] = preceding
            if index in musical_indices:
                preceding = index

    resolved = []
    for item in constructs:
        if (
            item.kind in {"tie", "slur"}
            and item.start_event_index is not None and item.end_event_index is not None
        ):
            parent = _nearest_parent(spans, item)
            child_end = last_child_end.get(item.construct_id)
            if (
                item.kind == "tie" and not item.visual_only
                and child_end is not None and item.start_event_index < child_end
                and previous_note.get(item.end_event_index) == child_end
            ):
                item = replace(
                    item, visual_start_event_index=child_end,
                    visual_end_event_index=item.end_event_index,
                )
            item = replace(item, semantic_parent_id=parent.construct_id if parent else None)
        resolved.append(item)
    return resolved


def _nearest_parent(
    parents: list[SemanticConstruct],
    child: SemanticConstruct | SingletonParenthesisProvenance,
) -> SemanticConstruct | None:
    """Choose the shortest enclosing source span, then the earliest start on a tie."""
    return min(
        (parent for parent in parents if _strictly_contains(parent, child)),
        key=lambda item: (
            item.source_span.end.offset - item.source_span.start.offset,
            item.source_span.start.offset,
        ),
        default=None,
    )


def _strictly_contains(
    parent: SemanticConstruct, child: SemanticConstruct | SingletonParenthesisProvenance,
) -> bool:
    return (
        parent.source_span.start.offset < child.source_span.start.offset
        and child.source_span.end.offset < parent.source_span.end.offset
        and parent.start_event_index is not None
        and parent.end_event_index is not None
        and child.start_event_index is not None
        and child.end_event_index is not None
        and parent.start_event_index <= child.start_event_index
        and child.end_event_index <= parent.end_event_index
    )


__all__ = ["resolve_visual_chain_endpoints"]

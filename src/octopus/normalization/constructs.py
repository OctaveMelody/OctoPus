"""Pair source constructs, recover visual endpoints, and assign event roles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from octopus.normalization import brackets as model_brackets
from octopus.normalization.ties import _previous_musical_token_with_index, _same_tie_note
from octopus.normalization.types import (
    MusicEvent,
    SemanticConstruct,
    SingletonParenthesisProvenance,
)
from octopus.normalization.visual_chains import (
    _attach_singleton_provenance,
    _first_visible_event_index,
    _previous_visible_event_index,
    _strictly_contains,
    _visible_event_indices,
)
from octopus.parser.ast import (
    MusicToken,
    MusicTokenKind,
)
from octopus.parser.delimiters import DELIMITER_CLOSERS, OPENING_KINDS, DelimiterPair, DelimiterScan
from octopus.parser.source import SourceSpan


def _extract_semantic_constructs(
    tokens: tuple[MusicToken, ...],
    token_to_event_index: dict[int, int],
    voice_prefix: str,
    delimiter_scan: DelimiterScan,
    tie_closers: set[int],
) -> list[SemanticConstruct]:
    constructs: list[SemanticConstruct] = []
    discarded_singletons: list[SingletonParenthesisProvenance] = []
    pending: list[tuple[int, int, SingletonParenthesisProvenance]] = []
    counters: dict[tuple[str, str], int] = {}
    def next_id(kind: str, token: MusicToken) -> str:
        prefix = f"{voice_prefix}l{token.span.start.line}"
        key = (prefix, kind)
        counters[key] = counters.get(key, 0) + 1
        return f"{prefix}:{kind}:{counters[key]}"
    for token_index, token in enumerate(tokens):
        if token.kind in OPENING_KINDS:
            continue
        if token.kind in DELIMITER_CLOSERS:
            pair = delimiter_scan.pairs_by_closer.get(token_index)
            if pair is None:
                while token.kind == MusicTokenKind.SPAN_END and pending:
                    opener, first_close, singleton = pending[-1]
                    recovered = _finish_pending_curve(
                        tokens, token_to_event_index, opener, first_close, singleton,
                        token_index, next_id, first_close in tie_closers,
                    )
                    if recovered is None:
                        break
                    curve, also_rescue_older = recovered
                    constructs.append(curve)
                    pending.pop()
                    discarded_singletons.remove(singleton)
                    if not also_rescue_older:
                        break
                continue
            result = _resolve_delimiter_pair(
                tokens, token_to_event_index, pair, token_index, next_id,
                is_tie=token_index in tie_closers,
            )
            if isinstance(result, SingletonParenthesisProvenance):
                discarded_singletons.append(result)
                if pair.enclosing_span_index is None:
                    pending.append((pair.opener_index, token_index, result))
            elif result is not None:
                constructs.append(result)
            continue
        mark = _hosted_mark(token)
        if mark is None:
            continue
        host = _previous_visible_event_index(tokens, token_to_event_index, token_index)
        if host is None:
            continue
        kind, value = mark
        constructs.append(
            SemanticConstruct(
                construct_id=next_id(kind, token),
                kind=kind,
                source_span=token.span,
                start_event_index=token_to_event_index.get(token_index),
                host_event_index=host,
                event_indices=(host,),
                value=value,
                role_by_event_index=((host, "host"),),
            )
        )
    constructs, discarded_singletons = _promote_singleton_anchor(
        tokens,
        token_to_event_index,
        constructs,
        discarded_singletons,
        next_id,
    )
    dangling_span_openers = [
        (tokens[index].span.start.line, tokens[index].span.start.offset)
        for index in delimiter_scan.unmatched_openers
        if tokens[index].kind == MusicTokenKind.SPAN_START
    ]
    if dangling_span_openers:
        constructs = [
            replace(construct, inside_dangling_span=True)
            if construct.kind in {"slur", "tie"}
            and any(
                line == construct.source_span.start.line
                and offset < construct.source_span.start.offset
                for line, offset in dangling_span_openers
            )
            else construct
            for construct in constructs
        ]
    return _attach_singleton_provenance(constructs, discarded_singletons)


def _grace_group_has_musical_child(token: MusicToken) -> bool:
    return any(
        child.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and child.pitch not in {None, 8, 9}
        for child in token.children
    )


_MARK_KINDS = {
    MusicTokenKind.ANNOTATION,
    MusicTokenKind.DECORATION,
    MusicTokenKind.MODIFIER,
}


def _hosted_mark(token: MusicToken) -> tuple[str, str] | None:
    if token.kind in _MARK_KINDS:
        return token.kind.value, token.value or token.raw
    if token.kind == MusicTokenKind.GRACE_GROUP:
        if token.children and all(child.kind in _MARK_KINDS for child in token.children):
            first = token.children[0]
            return first.kind.value, first.value or first.raw
        if _grace_group_has_musical_child(token):
            return "grace", token.raw
    return None


def _resolve_delimiter_pair(
    tokens: tuple[MusicToken, ...],
    token_to_event_index: dict[int, int],
    pair: DelimiterPair,
    closer_index: int,
    next_id: Callable[[str, MusicToken], str],
    *,
    is_tie: bool,
) -> SemanticConstruct | SingletonParenthesisProvenance | None:
    opener_index = pair.opener_index
    opener = tokens[opener_index]
    opener_kind = opener.kind
    if opener_kind == MusicTokenKind.BRACKET_START and opener.attached_to_previous:
        start = _previous_visible_event_index(tokens, token_to_event_index, opener_index)
    else:
        start = _first_visible_event_index(
            tokens, token_to_event_index, opener_index + 1, closer_index
        )
    end = _previous_visible_event_index(tokens, token_to_event_index, closer_index + 1)
    if opener_kind == MusicTokenKind.TUPLET_START:
        kind = "tuplet"
    elif opener_kind == MusicTokenKind.SPAN_START:
        kind = "tie" if is_tie else "slur"
    elif opener_kind == MusicTokenKind.BLOCK_START:
        kind = "block"
    else:
        kind = "bracket"
    if start is None or end is None:
        return None
    visual_endpoints: tuple[int, int] | None = None
    if opener_kind == MusicTokenKind.SPAN_START and start == end:
        visual_endpoints = _attached_inner_span_visual_endpoints(
            tokens,
            token_to_event_index,
            opener_index,
            closer_index,
            outer_pair_index=pair.enclosing_span_index,
        )
        if visual_endpoints is None:
            return SingletonParenthesisProvenance(
                source_span=SourceSpan(opener.span.start, tokens[closer_index].span.end),
                source_text="".join(token.raw for token in tokens[opener_index : closer_index + 1]),
                start_event_index=start,
                end_event_index=end,
                preceding_event_index=_previous_visible_event_index(
                    tokens, token_to_event_index, opener_index
                ),
            )
        start, end = visual_endpoints
    event_indices = _visible_event_indices(
        tokens,
        token_to_event_index,
        opener_index + 1,
        closer_index,
    )
    if start not in event_indices:
        event_indices.insert(0, start)
    if end not in event_indices:
        event_indices.append(end)
    closer = tokens[closer_index]
    is_bracket = opener_kind == MusicTokenKind.BRACKET_START
    construct_id = next_id(kind, opener)
    return SemanticConstruct(
        construct_id=construct_id,
        kind=kind,
        source_span=SourceSpan(opener.span.start, closer.span.end),
        start_event_index=start,
        end_event_index=end,
        event_indices=tuple(event_indices),
        value=opener.value,
        source_text="".join(
            token.raw for token in tokens[opener_index : closer_index + 1]
        ),
        role_by_event_index=_span_roles(event_indices, start, end),
        visual_only=visual_endpoints is not None,
        ending_plus_count=(
            model_brackets.leading_bracket_plus_count(tokens, opener_index, closer_index)
            if is_bracket
            else 0
        ),
    )


def _span_roles(indices: list[int], start: int, end: int) -> tuple[tuple[int, str], ...]:
    if start == end:
        return ((start, "single"),)
    roles = {start: "start", end: "end"}
    return tuple((index, roles.get(index, "inside")) for index in indices)


def _first_token_for_event(token_to_event_index: dict[int, int], event: int) -> int | None:
    # A merged barline maps two tokens to the same event.
    return next((i for i, value in token_to_event_index.items() if value == event), None)


def _singleton_opener(
    tokens: tuple[MusicToken, ...], singleton: SingletonParenthesisProvenance,
) -> int | None:
    offset = singleton.source_span.start.offset
    return next((i for i, token in enumerate(tokens) if token.span.start.offset == offset), None)


def _attached_inner_span_visual_endpoints(
    tokens: tuple[MusicToken, ...],
    token_to_event_index: dict[int, int],
    opener_index: int,
    closer_index: int,
    *,
    outer_pair_index: int | None,
) -> tuple[int, int] | None:
    if outer_pair_index is None:
        return None
    previous_note = _previous_musical_token_with_index(tokens, opener_index)
    current_note = _previous_musical_token_with_index(tokens, closer_index + 1)
    if previous_note is None or current_note is None:
        return None
    previous_note_index, previous_note_token = previous_note
    current_note_index, current_note_token = current_note
    if previous_note_index == current_note_index:
        return None
    if not _same_tie_note(previous_note_token, current_note_token):
        return None
    start = token_to_event_index.get(previous_note_index)
    end = token_to_event_index.get(current_note_index)
    if start is None or end is None:
        return None
    return start, end


def _finish_pending_curve(
    tokens: tuple[MusicToken, ...],
    token_to_event_index: dict[int, int],
    opener: int,
    first_close: int,
    singleton: SingletonParenthesisProvenance,
    closer: int,
    next_id: Callable[[str, MusicToken], str],
    first_close_is_tie: bool,
) -> tuple[SemanticConstruct, bool] | None:
    immediate_close = closer == first_close + 2 and tokens[closer].attached_to_previous
    dotted = (
        closer + 1 < len(tokens) and tokens[closer + 1].kind == MusicTokenKind.MODIFIER
        and tokens[closer + 1].attached_to_previous and tokens[closer + 1].raw == "."
    )
    if not (immediate_close or dotted):
        return None
    start = singleton.start_event_index
    end = _previous_visible_event_index(tokens, token_to_event_index, closer)
    if end is None or start == end:
        return None
    first = _first_token_for_event(token_to_event_index, start)
    last = _first_token_for_event(token_to_event_index, end)
    if first is None or last is None:
        return None
    adjacent = (
        immediate_close and tokens[first].is_duration_bearing and last == closer - 1
        and _same_tie_note(tokens[first], tokens[last])
    )
    if not adjacent and not dotted:
        return None
    kind = "tie" if dotted or first_close_is_tie else "slur"
    indices = _visible_event_indices(tokens, token_to_event_index, first, last + 1)
    curve = SemanticConstruct(
        construct_id=next_id(kind, tokens[opener if adjacent else closer]),
        kind=kind,
        source_span=SourceSpan(tokens[opener].span.start, tokens[closer].span.end),
        source_text="".join(token.raw for token in tokens[opener : closer + 1]),
        start_event_index=start,
        end_event_index=end,
        event_indices=tuple(indices),
        role_by_event_index=_span_roles(indices, start, end),
        value=tokens[opener].value if adjacent else None,
        visual_only=not dotted,
    )
    # An adjacent curve originally finished at the first close. The dotted orphan
    # still gets its single opportunity to rescue an earlier discarded singleton.
    return curve, adjacent and dotted


def _promote_singleton_anchor(
    tokens: tuple[MusicToken, ...],
    token_to_event_index: dict[int, int],
    constructs: list[SemanticConstruct],
    discarded_singletons: list[SingletonParenthesisProvenance],
    next_id: Callable[[str, MusicToken], str],
) -> tuple[list[SemanticConstruct], list[SingletonParenthesisProvenance]]:
    """Draw a lone same-pitch singleton as the enclosing span's visual anchor."""
    for singleton in tuple(discarded_singletons):
        parents = [
            parent
            for parent in constructs
            if parent.kind in {"tie", "slur"}
            and not parent.visual_only
            and _strictly_contains(parent, singleton)
        ]
        if not parents:
            continue
        parent = min(
            parents,
            key=lambda item: item.source_span.end.offset - item.source_span.start.offset,
        )
        parent_start = parent.start_event_index
        parent_end = parent.end_event_index
        if parent_start is None or parent_end is None:
            continue
        siblings = [
            item
            for item in discarded_singletons
            if _strictly_contains(parent, item)
        ]
        if len(siblings) != 1:
            continue
        has_other_child = any(
            item is not parent
            and item.kind in {"tie", "slur"}
            and parent.source_span.start.offset < item.source_span.start.offset
            and item.source_span.end.offset < parent.source_span.end.offset
            for item in constructs
        )
        if has_other_child:
            continue
        start_token_index = _first_token_for_event(token_to_event_index, parent_start)
        end_token_index = _first_token_for_event(token_to_event_index, singleton.start_event_index)
        opener_index = _singleton_opener(tokens, singleton)
        if (
            start_token_index is None
            or end_token_index is None
            or opener_index is None
            or parent_start == singleton.start_event_index
            or not _same_tie_note(tokens[start_token_index], tokens[end_token_index])
        ):
            continue
        constructs.append(
            SemanticConstruct(
                construct_id=next_id("tie", tokens[opener_index]),
                kind="tie",
                source_span=singleton.source_span,
                start_event_index=parent_start,
                end_event_index=singleton.start_event_index,
                event_indices=(parent_start, singleton.start_event_index),
                source_text=singleton.source_text,
                role_by_event_index=(
                    (parent_start, "start"),
                    (singleton.start_event_index, "end"),
                ),
                visual_only=True,
            )
        )
        discarded_singletons.remove(singleton)
    return constructs, discarded_singletons


def _annotate_construct_roles(
    events: list[MusicEvent],
    constructs: list[SemanticConstruct],
) -> list[MusicEvent]:
    by_event: dict[int, list[tuple[str, str]]] = {}
    for construct in constructs:
        if construct.visual_only:
            continue
        role_map = dict(construct.role_by_event_index)
        for event_index in construct.event_indices:
            role = role_map.get(event_index, "inside")
            by_event.setdefault(event_index, []).append((construct.construct_id, role))
        if construct.host_event_index is not None:
            by_event.setdefault(construct.host_event_index, []).append(
                (construct.construct_id, "host")
            )
    annotated: list[MusicEvent] = []
    for event in events:
        refs = by_event.get(event.index, [])
        if not refs:
            annotated.append(event)
            continue
        annotated.append(
            replace(
                event,
                construct_ids=tuple(construct_id for construct_id, _role in refs),
                construct_roles=tuple(f"{construct_id}:{role}" for construct_id, role in refs),
            )
        )
    return annotated

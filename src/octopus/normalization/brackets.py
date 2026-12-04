"""Document-level repeat-ending topology reconciliation."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from itertools import groupby

from octopus.normalization.builders import _PageBuilder, _VoiceBuilder
from octopus.normalization.types import MusicEvent, SemanticConstruct
from octopus.parser.ast import LineNode, MusicLine, MusicToken, MusicTokenKind
from octopus.parser.source import SourceSpan

AnnotateConstructRoles = Callable[
    [list[MusicEvent], list[SemanticConstruct]],
    list[MusicEvent],
]


def reconcile_document_brackets(
    pages: Sequence[_PageBuilder],
    lines: Sequence[LineNode],
    annotate_construct_roles: AnnotateConstructRoles,
) -> None:
    """Pair repeat endings across system/page boundaries and project local segments."""

    # Per voice, remember token bounds, document-wide closing order and the line-local slash.
    pairs_by_voice: dict[int, list[tuple[int, int, int, bool]]] = {}
    stacks: dict[int, list[int]] = {}
    token_streams: dict[int, list[MusicToken]] = {}
    pair_number = 0
    for line in lines:
        if not isinstance(line, MusicLine):
            continue
        stack = stacks.setdefault(line.voice, [])
        stream = token_streams.setdefault(line.voice, [])
        for token_index, token in enumerate(line.tokens):
            if token.kind == MusicTokenKind.BRACKET_START:
                stack.append(len(stream))
            elif token.kind == MusicTokenKind.BRACKET_END and stack:
                pair_number += 1
                explicit_close = not _slash_follows(line.tokens, token_index)
                pairs_by_voice.setdefault(line.voice, []).append(
                    (stack.pop(), len(stream), pair_number, explicit_close)
                )
            stream.append(token)

    builders_by_voice: dict[int, list[_VoiceBuilder]] = {}
    for page in pages:
        for system in page.systems:
            for voice_number, voice in system.voices.items():
                builders_by_voice.setdefault(voice_number, []).append(voice)

    for voice_number, pairs in pairs_by_voice.items():
        builders = builders_by_voice.get(voice_number, [])
        recognized_spans = {
            (construct.source_span.start.offset, construct.source_span.end.offset)
            for voice in builders
            for construct in voice.constructs
            if construct.kind == "bracket"
        }
        for voice in builders:
            voice.constructs = [
                construct for construct in voice.constructs if construct.kind != "bracket"
            ]
        visible_events = sorted(
            (
                (owner, event) for owner, voice in enumerate(builders)
                for event in voice.events if is_visible_music_token(event)
            ),
            key=lambda entry: entry[1].span.start.offset,
        )
        stream = token_streams[voice_number]
        for start, end, ordinal, explicit_close in pairs:
            written = stream[start : end + 1]
            offsets = (written[0].span.start.offset, written[-1].span.end.offset)
            _project_document_bracket(
                builders, visible_events, written, ordinal,
                reserves_clearance=offsets in recognized_spans, explicit_close=explicit_close,
            )
        for voice in builders:
            voice.events = annotate_construct_roles(voice.events, voice.constructs)


def _slash_follows(tokens: Sequence[MusicToken], index: int) -> bool:
    return (
        index + 1 < len(tokens)
        and tokens[index + 1].kind == MusicTokenKind.MODIFIER
        and tokens[index + 1].raw == "/"
    )


def _project_document_bracket(
    builders: list[_VoiceBuilder],
    visible_events: list[tuple[int, MusicEvent]],
    written: list[MusicToken],
    ordinal: int,
    reserves_clearance: bool,
    explicit_close: bool,
) -> None:
    opener, closer = written[0], written[-1]
    opener_offset = opener.span.start.offset
    closer_offset = closer.span.end.offset
    inside = [
        (owner, event) for owner, event in visible_events
        if opener_offset <= event.span.start.offset < closer_offset
    ]
    if opener.attached_to_previous:
        previous = next(
            (
                (owner, event) for owner, event in reversed(visible_events)
                if event.span.end.offset <= opener_offset
            ),
            None,
        )
        if previous is not None:
            inside.insert(0, previous)
    if not inside:
        return

    construct_id = f"document:bracket:{ordinal}"
    source_span = SourceSpan(opener.span.start, closer.span.end)
    source_text = "".join(token.raw for token in written)
    plus_count = leading_bracket_plus_count(written, 0, len(written) - 1)
    open_start = _slash_follows(written, 0)
    by_builder: dict[int, list[MusicEvent]] = {}
    for owner, event in inside:
        by_builder.setdefault(owner, []).append(event)

    for owner, segment in by_builder.items():
        voice = builders[owner]
        # A bracket that spans several source lines inside one system is
        # projected as one segment per line, mirroring the cross-system case
        # (corpus-verified: Horizon p1 draws a per-line segment for each of
        # its two bracket lines; wrapped rows of one source line stay a
        # single segment anchored at the first row, As-Wished - Choir p2).
        for _, line_events in groupby(segment, key=lambda event: event.span.start.line):
            sub_segment = list(line_events)
            start = sub_segment[0]
            end = sub_segment[-1]
            roles = tuple(
                (
                    event.index,
                    "start"
                    if event is start
                    else "end" if event is end else "inside",
                )
                for event in sub_segment
            )
            voice.constructs.append(
                SemanticConstruct(
                    construct_id=construct_id,
                    kind="bracket",
                    source_span=source_span,
                    start_event_index=start.index,
                    end_event_index=end.index,
                    event_indices=tuple(event.index for event in sub_segment),
                    source_text=source_text,
                    role_by_event_index=roles,
                    ending_plus_count=plus_count,
                    ending_is_first_segment=start is inside[0][1],
                    ending_is_last_segment=end is inside[-1][1],
                    ending_explicit_close=explicit_close,
                    ending_reserves_clearance=reserves_clearance,
                    ending_open_start=open_start,
                )
            )


def leading_bracket_plus_count(
    tokens: Sequence[MusicToken],
    opener_index: int,
    closer_index: int,
) -> int:
    """Count leading repeat-ending modifiers before its first visible event."""

    count = 0
    for token in tokens[opener_index + 1 : closer_index]:
        if is_visible_music_token(token):
            break
        if token.kind == MusicTokenKind.MODIFIER:
            count += token.raw.count("+")
    return count


def is_visible_music_token(token: MusicToken | MusicEvent) -> bool:
    return token.kind in {
        MusicTokenKind.NOTE,
        MusicTokenKind.REST,
        MusicTokenKind.RHYTHM_NOTE,
        MusicTokenKind.HIDDEN_REST,
        MusicTokenKind.BARLINE,
        MusicTokenKind.EXTENSION,
    }


__all__ = [
    "is_visible_music_token",
    "leading_bracket_plus_count",
    "reconcile_document_brackets",
]

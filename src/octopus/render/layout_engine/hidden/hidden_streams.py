"""Hidden-stream placeholder construction for aligned layout voices."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction

from octopus.normalization.brackets import is_visible_music_token
from octopus.normalization.types import MusicEvent, SemanticConstruct
from octopus.parser.ast import MusicTokenKind
from octopus.parser.source import SourceSpan
from octopus.render.core.layout_types import LayoutEvent, _SyntheticIndexAllocator
from octopus.render.layout_engine.streams import split_events_into_measures
from octopus.render.layout_engine.visibility import (
    is_bz_placeholder_event,
    is_dsb_placeholder_event,
)

from .leading_dsb import is_leading_dsb_construct

BZ_PLACEHOLDER_INDEX_START = -100000


def outer_bz_constructs(
    constructs: tuple[SemanticConstruct, ...],
) -> tuple[SemanticConstruct, ...]:
    """Return each BZ source stream once, including any nested BZ contents."""
    blocks = tuple(
        construct
        for construct in constructs
        if construct.kind == "block" and construct.value == "bz"
    )
    return tuple(
        block
        for block in blocks
        if not any(
            parent.source_span.start.offset < block.source_span.start.offset
            and parent.source_span.end.offset >= block.source_span.end.offset
            for parent in blocks
        )
    )


@dataclass(frozen=True)
class BlockTailIdentity:
    dsb_tail_barline_indices: frozenset[int]
    dsb_tail_advance_indices: frozenset[int]
    dsb_placeholder_barline_indices: frozenset[int]
    dsb_generated_tail_reference_indices: frozenset[int]
    bz_tail_barline_indices: frozenset[int]

    def block_for_event(self, event: MusicEvent) -> str | None:
        if is_bz_placeholder_event(event):
            return "bz-placeholder"
        if is_dsb_placeholder_event(event):
            return "dsb-placeholder"
        if event.index in self.dsb_tail_barline_indices:
            return "dsb-tail"
        return None

    def advances_slot(self, event: MusicEvent, *, bz_reserve_slots: bool = True) -> bool:
        if bz_reserve_slots and event.index in self.bz_tail_barline_indices:
            return False
        return (
            event.index not in self.dsb_tail_barline_indices
            or event.index in self.dsb_tail_advance_indices
        )

    def is_dsb_generated_tail_reference(self, event: MusicEvent) -> bool:
        return event.index in self.dsb_generated_tail_reference_indices


def hidden_rest_placeholder_event(reference: MusicEvent, index: int) -> MusicEvent:
    return MusicEvent(
        index=index,
        kind=MusicTokenKind.HIDDEN_REST,
        raw="8",
        span=reference.span,
        code="8",
        source_code="8",
        render_code="8",
        pitch=8,
        time="0",
        audio="",
    )


def empty_alignment_placeholder_event(
    reference: MusicEvent,
    index: int,
    raw: str,
) -> MusicEvent:
    return MusicEvent(
        index=index,
        kind=MusicTokenKind.HIDDEN_REST,
        raw=raw,
        span=reference.span,
        code="",
        source_code="",
        render_code="",
        pitch=None,
        time="1",
        audio="",
    )


def bz_placeholder_event(reference: MusicEvent, index: int) -> MusicEvent:
    return empty_alignment_placeholder_event(reference, index, "{bz-placeholder}")


def block_events(
    block: SemanticConstruct, source: dict[int, MusicEvent],
) -> list[MusicEvent]:
    return [
        source[i] for i in block.event_indices if i in source and is_visible_music_token(source[i])
    ]


def bz_spans(
    events: tuple[MusicEvent, ...], constructs: tuple[SemanticConstruct, ...],
) -> Iterator[tuple[SemanticConstruct, int, int]]:
    """Yield each outer BZ block, its source measure count and its legacy gap count."""
    blocks = outer_bz_constructs(constructs)
    if not blocks:
        return
    source = {event.index: event for event in events}
    for block in blocks:
        hidden = block_events(block, source)
        count = sum(event.kind != MusicTokenKind.BARLINE for event in hidden)
        if count:
            yield block, len(split_events_into_measures(hidden)), count // 2


def _following(
    event: MusicEvent, block: SemanticConstruct,
) -> bool:
    return (
        block.end_event_index is not None and event.index > block.end_event_index
        and event.span.start.line == block.source_span.end.line
    )


def bz_gap_owners(
    visible: list[MusicEvent], block: SemanticConstruct, count: int, *, source_only: bool,
) -> Iterator[int]:
    """Only spill transfers exclude synthetic events before counting the first N owners."""
    if not count:
        return
    for event in visible:
        if source_only and event.index < 0:
            continue
        if _following(event, block) and event.kind != MusicTokenKind.BARLINE:
            yield event.index
            count -= 1
            if not count:
                return


def with_bz_placeholders(
    visible_events: list[MusicEvent],
    events: tuple[MusicEvent, ...],
    constructs: tuple[SemanticConstruct, ...],
    *,
    reserve_slots: bool = True,
) -> list[MusicEvent]:
    """Reserve legacy single-row gaps and retain zero-time empty host anchors.

    In a multi-voice system, ordinary melody durations own the shared grid.
    The legacy one-quarter BZ gaps must not be counted as musical beats there.
    """
    gaps: Counter[int] = Counter()
    host_spans: list[SourceSpan] = []
    for block, measures, count in bz_spans(events, constructs):
        if block.end_event_index is None:
            continue
        if reserve_slots:
            gaps.update(bz_gap_owners(visible_events, block, count, source_only=False))
        # Empty target measures still need a zero-time host for row allocation.
        end = block.source_span.end
        following = [e for e in visible_events if e.span.start.offset >= end.offset]
        if not following:
            host_spans.append(SourceSpan(end, end))
        for target in split_events_into_measures(following)[:measures]:
            if len(target) == 1 and target[0].kind == MusicTokenKind.BARLINE:
                start = target[0].span.start
                host_spans.append(SourceSpan(start, start))

    if not gaps and not host_spans:
        return visible_events.copy()

    # Gaps receive their synthetic indices before all hosts, in visible source order.
    indices = _SyntheticIndexAllocator(BZ_PLACEHOLDER_INDEX_START)
    result: list[MusicEvent] = []
    for event in visible_events:
        result.append(event)
        for _ in range(gaps[event.index]):
            result.append(bz_placeholder_event(event, indices.take()))
    hosts = [
        MusicEvent(
            index=indices.take(), kind=MusicTokenKind.HIDDEN_REST, raw="{bz-host-placeholder}",
            span=span, code="", source_code="", render_code="", pitch=None, time="0", audio="",
        )
        for span in host_spans
    ]
    for host in reversed(hosts):
        insertion = next(
            (
                index
                for index, event in enumerate(result)
                if event.span.start.offset >= host.span.start.offset
            ),
            len(result),
        )
        result.insert(insertion, host)
    return result


def block_tail_identity(
    visible_events: list[MusicEvent],
    events: tuple[MusicEvent, ...],
    constructs: tuple[SemanticConstruct, ...],
) -> BlockTailIdentity:
    blocks = [c for c in constructs if c.kind == "block" and c.end_event_index is not None]
    source = {event.index: event for event in events} if blocks else {}
    tails: set[int] = set()
    advances: set[int] = set()
    placeholders: set[int] = set()
    generated: set[int] = set()
    bz_tails: set[int] = set()
    for block in blocks:
        if block.value == "bz":
            bar = next((e for e in visible_events
                        if e.kind == MusicTokenKind.BARLINE and _following(e, block)), None)
            if bar is not None:
                bz_tails.add(bar.index)
            continue
        if block.value not in {None, "dsb"} or is_leading_dsb_construct(
            block, visible_events, constructs
        ):
            continue
        hidden = block_events(block, source)
        count = sum(event.kind == MusicTokenKind.BARLINE for event in hidden)
        if not count:
            if not any(e.kind == MusicTokenKind.BARLINE and _following(e, block) for e in events):
                generated.update(e.index for e in visible_events
                                 if e.kind != MusicTokenKind.BARLINE and _following(e, block))
            continue
        bars = [e.index for e in visible_events
                if e.kind == MusicTokenKind.BARLINE and _following(e, block)]
        tails.update(bars[:count])
        if block.value == "dsb" and count == 1:
            advances.update(bars[:1])
        # An unfinished segment after a written bar owns one extra tail and gap.
        if len(bars) > count and hidden[-1].kind != MusicTokenKind.BARLINE:
            tails.add(bars[count])
            advances.add(bars[count])
            placeholders.add(bars[count])

    return BlockTailIdentity(
        dsb_tail_barline_indices=frozenset(tails),
        dsb_tail_advance_indices=frozenset(advances),
        dsb_placeholder_barline_indices=frozenset(placeholders),
        dsb_generated_tail_reference_indices=frozenset(generated),
        bz_tail_barline_indices=frozenset(bz_tails),
    )


def generated_tail_barline(reference: MusicEvent) -> MusicEvent:
    return MusicEvent(
        index=-1,
        kind=MusicTokenKind.BARLINE,
        raw="|*",
        span=reference.span,
        code="|w",
        time="0",
        audio="",
    )


def with_dsb_placeholders(
    visible_events: list[MusicEvent],
    events: tuple[MusicEvent, ...],
    constructs: tuple[SemanticConstruct, ...],
) -> list[MusicEvent]:
    tail_identity = block_tail_identity(visible_events, events, constructs)
    placeholders_before = tail_identity.dsb_placeholder_barline_indices
    if not placeholders_before:
        return visible_events

    result: list[MusicEvent] = []
    placeholder_indices = _SyntheticIndexAllocator(-150000)
    for event in visible_events:
        if event.index in placeholders_before:
            result.append(
                empty_alignment_placeholder_event(
                    event,
                    placeholder_indices.take(),
                    "{dsb-placeholder}",
                )
            )
        result.append(event)
    return result


@dataclass(frozen=True)
class HiddenDsbStreamGroup:
    onset: Fraction
    items: tuple[LayoutEvent, ...]


def event_duration_fraction(event: MusicEvent) -> Fraction:
    if event.duration is not None:
        return Fraction(event.duration.numerator, event.duration.denominator)
    if event.time in {None, ""}:
        return Fraction(0, 1)
    return Fraction(str(event.time))


def hidden_dsb_stream_groups(
    hidden_measure: list[LayoutEvent],
    *,
    group_unit: Fraction,
) -> list[HiddenDsbStreamGroup]:
    groups: list[HiddenDsbStreamGroup] = []
    onset = group_onset = Fraction()
    group: list[LayoutEvent] = []
    for item in hidden_measure:
        if item.event.kind == MusicTokenKind.BARLINE:
            continue
        duration = event_duration_fraction(item.event)
        if group:
            elapsed = onset - group_onset
            tied = elapsed + duration <= 1 and continues_same_slur_group(group[-1], item)
            if not tied and (elapsed >= group_unit or starts_slur_group(item) or duration >= 1):
                groups.append(HiddenDsbStreamGroup(group_onset, tuple(group)))
                group.clear()
                group_onset = onset
        group.append(item)
        onset += duration
    if group:
        groups.append(HiddenDsbStreamGroup(group_onset, tuple(group)))
    return groups


def continues_same_slur_group(item: LayoutEvent, next_item: LayoutEvent) -> bool:
    item_slurs = {
        role.rsplit(":", 1)[0]
        for role in item.event.construct_roles
        if ":slur:" in role and role.endswith(":start")
    }
    next_slurs = {
        role.rsplit(":", 1)[0]
        for role in next_item.event.construct_roles
        if ":slur:" in role and role.endswith(":end")
    }
    return bool(item_slurs.intersection(next_slurs))


def starts_slur_group(item: LayoutEvent) -> bool:
    return any(":slur:" in role and role.endswith(":start") for role in item.event.construct_roles)


def _takes_onset(item: LayoutEvent) -> bool:
    return (
        item.event.kind != MusicTokenKind.BARLINE
        and item.block not in {"bz-placeholder", "dsb-placeholder"}
    )


def target_slot_at_or_after_onset(
    target_slots_by_onset: list[tuple[Fraction, int]],
    onset: Fraction,
    *,
    default: int,
) -> int:
    for target_onset, slot in target_slots_by_onset:
        if target_onset >= onset:
            return slot
    if target_slots_by_onset:
        return target_slots_by_onset[-1][1]
    return default


def align_dsb_measure(
    hidden: list[LayoutEvent], target: list[LayoutEvent], beat_unit: Fraction,
) -> None:
    """Assign stream slots, then exact onsets, then translate unbeamed groups."""
    bars = [item for item in target if item.event.kind == MusicTokenKind.BARLINE]
    bar = bars[0] if bars else None
    generated = bar is not None and bar.block == "dsb-tail" and bar.event.index < 0
    if generated and bar is not None and hidden[-1].event.kind != MusicTokenKind.BARLINE:
        last = hidden[-1]
        hidden.append(LayoutEvent(
            generated_tail_barline(last.event), bar.x, bar.y - 28.0, last.page_index,
            last.voice, bar.line, bar.slot, block="dsb-hidden-tail", stream_slot=bar.slot,
        ))

    slots: list[tuple[Fraction, int]] = []
    onset = Fraction()
    for item in target:
        if _takes_onset(item):
            slots.append((onset, item.slot))
        onset += event_duration_fraction(item.event)
    groups = hidden_dsb_stream_groups(hidden, group_unit=beat_unit)
    for group in groups:
        slot = target_slot_at_or_after_onset(slots, group.onset, default=group.items[0].slot)
        for item in group.items:
            item.stream_slot = slot
    hidden_bars = [item for item in hidden if item.event.kind == MusicTokenKind.BARLINE]
    for item in hidden_bars:
        item.stream_slot = bar.slot if bar is not None else item.slot
        if generated:
            item.block = "dsb-hidden-tail"

    # Only explicit continuation cohorts with equal written rhythms use exact slots.
    notes = [item for item in hidden if _takes_onset(item)]
    hosts = [item for item in target if _takes_onset(item)]
    if (
        len(notes) == len(hosts)
        and any("~" in item.event.raw for item in notes + hosts)
        and all(event_duration_fraction(a.event) == event_duration_fraction(b.event)
                for a, b in zip(notes, hosts, strict=True))
    ):
        for item, host in zip(notes + hidden_bars, hosts + bars, strict=False):
            item.onset_slot = host.slot
            item.onset_aligned = True
            item.x = host.x

    # Beams retain their intra-group geometry. Unbeamed groups move as a unit.
    if any(i.event.duration_slashes for i in hidden if i.event.kind != MusicTokenKind.BARLINE):
        return
    by_slot = {i.slot: i for i in target if i.event.kind != MusicTokenKind.BARLINE}
    for group in groups:
        first = group.items[0]
        if first.stream_slot is not None and first.stream_slot in by_slot:
            delta = by_slot[first.stream_slot].x - first.x
            for item in group.items:
                item.x += delta
    if bar is not None:
        for item in hidden_bars:
            item.x = bar.x

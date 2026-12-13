"""Duration-line elements: the bracketed duration annotations under note rows."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import groupby

from ...model.model_normalize import MusicEvent
from ...parser.ast import MusicTokenKind
from ..layout_engine.streams import meter_beat_duration
from ..layout_engine.visibility import is_bz_placeholder_event
from .annotations import _inline_time_signature
from .elements import SvgElement, _format_reference_number
from .layout_types import LayoutEvent, LayoutPage
from .source_timing import duration_marker_in_event as marked

MAX_DURATION_LINE_LEVEL = 4


def duration_line_elements(layout: LayoutPage) -> list[SvgElement]:
    # Stable sort by the top of the entire row. Stacked continuations keep their
    # source order even when an individual group sits below the main baseline.
    rows = _grouped_rows(layout, True)
    elements = []
    for _, groups in sorted(rows, key=lambda row: row[0]):
        for group in groups:
            levels = min(
                MAX_DURATION_LINE_LEVEL, max(item.event.duration_slashes for item in group)
            )
            for level in range(1, levels + 1):
                elements.extend(_beam_runs(group, level))
    return elements


def _beam_runs(group: tuple[LayoutEvent, ...], level: int) -> list[SvgElement]:
    runs = groupby(group, lambda item: item.event.duration_slashes >= level)
    return [_duration_line(list(run), level) for draw, run in runs if draw]


def duration_source_groups(
    layout: LayoutPage, *, include_hidden: bool = False
) -> list[tuple[LayoutEvent, ...]]:
    return [group for _, groups in _grouped_rows(layout, include_hidden) for group in groups]


def _grouped_rows(
    layout: LayoutPage, include_hidden: bool
) -> list[tuple[float, list[tuple[LayoutEvent, ...]]]]:
    by_row: dict[tuple[object, ...], list[LayoutEvent]] = {}
    for item in layout.events:
        by_row.setdefault(("visible", item.voice, item.line), []).append(item)
    if include_hidden:
        for item in layout.hidden_events:
            key = (
                "hidden",
                item.block,
                _hidden_block_identity(item),
                item.voice,
                item.line,
                item.event.span.start.line,
            )
            by_row.setdefault(key, []).append(item)
    result = []
    inline_signatures = {
        (mark.host.voice, mark.host.line, mark.host.slot): signature
        for mark in layout.marks
        if (signature := _inline_time_signature(mark)) is not None
    }
    stream_states: dict[tuple[object, ...], tuple[int, _DurationGroupState]] = {}
    for row_key, row in by_row.items():
        sorted_row = sorted(row, key=lambda event: (event.slot, event.x, event.event.index))
        first = sorted_row[0]
        source_voice = layout.source_voice_by_line.get(first.event.span.start.line, first.voice)
        stream_key = (
            ("hidden", source_voice, first.voice, first.block, _hidden_block_identity(first))
            if row_key[0] == "hidden"
            else ("visible", source_voice)
        )
        declaration, time_sig = layout.meter_by_system.get(
            first.system_index, (0, layout.header.time_sig)
        )
        previous = stream_states.get(stream_key)
        if previous is None or previous[0] != declaration:
            state = _DurationGroupState(meter_beat_duration(time_sig))
            stream_states[stream_key] = (declaration, state)
        else:
            state = previous[1]
            if state.beat == 1:
                state.on_barline()
        groups: list[tuple[LayoutEvent, ...]] = []
        state.groups = groups
        result.append((min(item.y for item in row), groups))
        for row_index, item in enumerate(sorted_row):
            event = item.event
            if event.kind == MusicTokenKind.BARLINE:
                if event.index < 0 and event.source_code is None and event.render_code is None:
                    # Layout-only row-tail bars close the physical beam; they do not
                    # supply a measure boundary in the source rhythm.
                    state.close_group()
                    continue
                state.on_barline()
                signature = inline_signatures.get((item.voice, item.line, item.slot))
                if signature is not None:
                    state.beat = meter_beat_duration("/".join(signature))
                continue
            if is_bz_placeholder_event(event):
                continue
            if event.kind == MusicTokenKind.HIDDEN_REST or event.duration_slashes == 0:
                state.on_run_break(
                    event, (sorted_row[i] for i in range(row_index + 1, len(sorted_row)))
                )
            else:
                state.add_short_note(item, _grouping_duration(event))
        state.close_group()
    return result


def _break_duration(event: MusicEvent, beat: Fraction) -> Fraction:
    # Hidden rests never advance beam time. Compound meters count raw dashes.
    if event.kind == MusicTokenKind.HIDDEN_REST:
        return Fraction()
    if event.kind == MusicTokenKind.EXTENSION:
        if beat == 1:
            return Fraction()
        if event.duration is None:
            return Fraction(event.time or "0")
        return Fraction(max(event.raw.count("-"), 1))
    d = event.duration
    return Fraction(d.numerator, d.denominator) if d else Fraction()


@dataclass
class _DurationGroupState:
    """Track compound-meter phase across physical rows without drawing across rows."""

    beat: Fraction
    onset: Fraction = Fraction()
    group_start: Fraction = Fraction()
    window: int = 0
    primed: bool = False
    isolate: bool = False
    group: list[LayoutEvent] = field(default_factory=list)
    groups: list[tuple[LayoutEvent, ...]] = field(default_factory=list)

    def close_group(self) -> None:
        if self.group:
            self.groups.append(tuple(self.group))
            self.group.clear()

    def on_barline(self) -> None:
        self.close_group()
        self.onset = Fraction()
        self.primed = self.isolate = False

    def on_run_break(self, event: MusicEvent, following: Iterable[LayoutEvent]) -> None:
        duration = _break_duration(event, self.beat)
        tied = marked(event, "~")
        rest = (
            event.kind == MusicTokenKind.HIDDEN_REST
            or event.duration is None
            or not event.duration.numerator
        )
        # A pending tie takes priority over isolation after a tied rest.
        pulled = bool(self.group) and marked(self.group[-1].event, "~")
        if not pulled:
            self.close_group()
        self.isolate = tied and rest and not pulled
        # Let an on-grid run that continues into another beat use its normal
        # measure windows. A short run ending at the bar retains its initial stub.
        ends_offbeat = (self.onset + duration) % self.beat != 0
        if (tied and not rest) or (
            self.beat == 1
            and duration > 0
            and duration % self.beat != 0
            and (ends_offbeat or not _short_run_continues(following, self.beat))
        ):
            self.primed = True
        self.onset += duration

    def add_short_note(self, item: LayoutEvent, duration: Fraction) -> None:
        end = self.onset + duration
        # A note ending on a beat edge belongs to the earlier window.
        window = end // self.beat - int(end % self.beat == 0)
        tied = marked(item.event, "~")
        pulled = bool(self.group) and marked(self.group[-1].event, "~")
        if self.group and not pulled and window != self.window:
            if not tied or end - self.group_start > self.beat:
                self.close_group()
        if not self.group:
            self.group_start, self.window = self.onset, window
            if self.isolate or (self.primed and duration >= Fraction(1, 2) and not tied):
                self.groups.append((item,))
                self.primed = self.isolate = False
                self.onset = end
                return
            self.primed = self.isolate = False
        if pulled:
            self.primed = False
        self.group.append(item)
        if (pulled and not tied) or marked(item.event, "^"):
            self.close_group()
        self.onset = end


def _short_run_continues(following: Iterable[LayoutEvent], beat: Fraction) -> bool:
    elapsed = Fraction()
    for item in following:
        event = item.event
        if is_bz_placeholder_event(event):
            continue
        if not event.duration_slashes or event.kind in (
            MusicTokenKind.BARLINE,
            MusicTokenKind.HIDDEN_REST,
        ):
            return False
        elapsed += _grouping_duration(event)
        if elapsed > beat:
            return True
        if marked(event, "^"):
            return False
    return False


def _grouping_duration(event: MusicEvent) -> Fraction:
    if event.duration is None:
        return Fraction(0, 1)
    duration = Fraction(event.duration.numerator, event.duration.denominator)
    written_duration = Fraction(
        2 ** (event.duration_dots + 1) - 1,
        2 ** (event.duration_slashes + event.duration_dots),
    )
    if duration == written_duration and any(":tuplet:" in role for role in event.construct_roles):
        return duration * Fraction(2, 3)
    return duration


def _hidden_block_identity(item: LayoutEvent) -> tuple[str, ...]:
    return tuple(
        construct_id for construct_id in item.event.construct_ids if ":block:" in construct_id
    )


def _duration_line(items: list[LayoutEvent], level: int) -> SvgElement:
    # A beam whose whole run sits on a bz block's raised bian line is drawn
    # two pixels higher than the standard offset (corpus census 2026-08-28:
    # both Azalea bz beams sit at note_y + 11, every other corpus beam keeps
    # note_y + 13).
    on_bian_line = all(item.block in {"bz", "bz-hidden"} for item in items)
    y = items[0].y + (11 if on_bian_line else 13) + (level - 1) * 3
    x1 = items[0].x - 6
    # A dotted short note that ends a multi-note group extends the beam past
    # its dot (+16); a solo dotted note keeps the standard +6 stub.
    last = items[-1].event
    x2 = items[-1].x + 16 if len(items) > 1 and last.duration_dots > 0 else items[-1].x + 6
    return SvgElement(
        tag="line",
        layer="duration",
        source_event_index=items[0].event.index,
        attrs=(
            ("x1", _format_reference_number(x1)),
            ("y1", f"{y:.0f}"),
            ("x2", _format_reference_number(x2)),
            ("y2", f"{y:.0f}"),
            ("data-type", "jianshixian"),
            ("stroke-width", "2"),
            ("stroke", "#1b1b1b"),
        ),
        construct_ids=items[0].event.construct_ids,
    )

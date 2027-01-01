"""Grace width and denominator policy for interval-based shared rows."""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
from typing import TypeAlias

from octopus.normalization.grace import grace_marker_width

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..beat_grid_engine.grace import (
    grace_expires_in_host_voice,
    grace_requires_host_timing,
)
from ..hidden.hidden_streams import event_duration_fraction
from ..profiles import SharedGraceReserve
from ..rows.row_signatures import row_event_onsets
from .models import GraceRawByVoice

_SharedGraceOwner: TypeAlias = Fraction | tuple[int, int]


def shared_grace_plan(
    rows: list[list[LayoutEvent]],
    grace_raw_by_voice: GraceRawByVoice,
    *,
    tied_expiry_beat: Fraction | None = None,
) -> tuple[tuple[SharedGraceReserve, ...], float]:
    """Use exact onsets for both the cursor and the denominator, even across unequal bars."""
    if not any(grace_raw_by_voice.values()):
        return (), 0.0
    times = [row_event_onsets(row) for row in rows]
    tags: dict[tuple[int, int], list[tuple[int, Fraction]]] = {}
    if len(rows) == 2 and all(rows) and rows[0][0].voice != rows[1][0].voice:
        for row, onsets in zip(rows, times, strict=True):
            for item, onset in zip(row, onsets, strict=True):
                if item.shared_beat_column is not None:
                    tags.setdefault(item.shared_beat_column, []).append((row[0].voice, onset))
    columns = {
        key: tuple(sorted(pair))
        for key, pair in tags.items()
        if len(pair) == 2 and pair[0][0] != pair[1][0]
    }

    def owner(item: LayoutEvent, onset: Fraction) -> _SharedGraceOwner:
        tag = item.shared_beat_column
        if tag is not None and tag in columns and not grace_requires_host_timing(item.event):
            return tag
        return onset

    adjusted: set[_SharedGraceOwner] = set()
    reserves: dict[_SharedGraceOwner, SharedGraceReserve] = {}
    for row, onsets in zip(rows, times, strict=True):
        voice = row[0].voice
        markers = grace_raw_by_voice.get(voice, {})
        if not markers:
            continue
        bars = []
        positions = {}
        for i, item in enumerate(row):
            positions[item.event.index] = i
            if item.event.kind == MusicTokenKind.BARLINE:
                bars.append(onsets[i])
            raw = markers.get(item.event.index)
            if raw is not None and item.event.duration_slashes == 1 and raw.count("/") == 1:
                adjusted.add(owner(item, onsets[i]))
        end = onsets[-1]
        if row[-1].event.kind != MusicTokenKind.BARLINE:
            end += event_duration_fraction(row[-1].event)
        # Catalog order breaks equal-width ties. The last source occurrence supplies the host.
        for index, raw in markers.items():
            if index not in positions:
                continue
            pos = positions[index]
            host, onset = row[pos].event, onsets[pos]
            key = owner(row[pos], onset)
            expiry = next((bar for bar in bars if bar > onset), end)
            payback = None
            if "~" in host.code:
                last = next(i for i, item in enumerate(row) if item.event.index == index)
                while last + 1 < len(row) and "~" in row[last].event.code:
                    last += 1
                if last + 1 < len(row) and row[last + 1].event.kind != MusicTokenKind.BARLINE:
                    payback = onsets[positions[row[last + 1].event.index]]
                if tied_expiry_beat is not None:
                    expiry = (onset // tied_expiry_beat + 1) * tied_expiry_beat
            reserve = SharedGraceReserve(
                onset=onset,
                width=float(grace_marker_width(raw)),
                expiry=expiry,
                tied="~" in host.code,
                expires_in_host_voice=grace_expires_in_host_voice(host),
                subdivision=raw.count("/"),
                host_voices=frozenset({voice}),
                onsets_by_voice=columns[key] if isinstance(key, tuple) else (),
                payback_onset=payback,
            )
            previous = reserves.get(key)
            if previous is not None:
                reserve = replace(
                    reserve if reserve.width >= previous.width else previous,
                    host_voices=previous.host_voices | reserve.host_voices,
                )
            reserves[key] = reserve
    return tuple(sorted(reserves.values(), key=lambda r: r.onset)), 9.0 * len(adjusted)


def shared_grace_cursor_width(
    timeline: tuple[SharedGraceReserve, ...],
    *,
    voice: int,
    onset: Fraction,
    at_barline: bool,
) -> float:
    """A coincident barline precedes its grace. A tied host can pay back at its first gap."""
    width = 0.0
    for reserve in timeline:
        start = next((t for v, t in reserve.onsets_by_voice if v == voice), reserve.onset)
        if onset < start or at_barline and onset == start:
            continue
        if (
            (reserve.tied or reserve.expires_in_host_voice)
            and voice in reserve.host_voices
            and onset >= reserve.expiry
        ):
            continue
        width += reserve.width
        if reserve.payback_onset is not None and onset >= reserve.payback_onset:
            width -= reserve.width
    return width

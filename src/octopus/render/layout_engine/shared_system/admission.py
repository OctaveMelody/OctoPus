"""Candidate selection and early rejection for shared-system layout."""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from types import MappingProxyType

from octopus.normalization.grace import grace_marker_width

from ...core.layout_types import LayoutEvent
from ..grid.shared_grid_policies import singing_rows
from ..rows.row_signatures import shared_measure_durations_match, shared_row_rhythm_signature
from ..shared_measure.slicing import common_bar_count
from ..signatures import measure_durations
from ..streams import full_measure_beats
from .models import SharedSystemAdmission, SharedSystemRequest


def _freeze[K, V](
    source: Mapping[int, Mapping[K, V]], voices: set[int] | None = None
) -> Mapping[int, Mapping[K, V]]:
    return MappingProxyType({
        v: MappingProxyType(dict(values)) for v, values in source.items()
        if voices is None or v in voices
    })


def first_onset_grace_width(
    left: float, origins: tuple[float, ...], widths: tuple[float, ...]
) -> float:
    """Only one shifted source may supply the shared grace reserve."""
    if not all(map(isfinite, (left, *origins, *widths))) or any(w < 0 for w in widths):
        raise ValueError("invalid system origin or grace reserve")
    shifted = [(x, w) for x, w in zip(origins, widths, strict=True) if x != left]
    if len(shifted) != 1:
        return 0.0
    x, width = shifted[0]
    return width if left + width == x else 0.0


def admit_shared_system(
    request: SharedSystemRequest, *, time_sig: str = ""
) -> SharedSystemAdmission | None:
    """Group by voice and line. Only missing voices with actual text veto sharing."""
    rows_by_voice: dict[int, dict[int, list[LayoutEvent]]] = {}
    for item in request.events:
        rows_by_voice.setdefault(item.voice, {}).setdefault(item.line, []).append(item)
    lyrics = request.lyric_text_by_voice
    singing = {v for v, parts in lyrics.items() if any(map(any, parts.values()))}
    if not singing <= rows_by_voice.keys():
        return None
    candidates = [row for lines in rows_by_voice.values() for row in lines.values()]
    bars = common_bar_count(candidates)
    origins = tuple(row[0].x for row in candidates)
    mixed = any(x != request.left for x in origins)
    # Require a full written measure for a one-bar pair, where pickups are ambiguous.
    full = full_measure_beats(time_sig) if bars == 1 else None
    single_measure = (
        full is not None and full > 0 and len(rows_by_voice) == len(candidates) == 2
        and not request.hidden_events and all(i.block is None for i in request.events)
        and all(measure_durations(row) == (full,) for row in candidates)
    )
    # An explicit blank verse still owns a slot.
    unequal = (
        request.system_row_count == len(candidates) == 2
        and len(candidates[0]) != len(candidates[1]) and len(set(origins)) == 1
        and not any(texts for parts in lyrics.values() for texts in parts.values())
        and (single_measure or (bars >= 2 and shared_measure_durations_match(candidates)))
    )
    four = (
        mixed and len(rows_by_voice) == len(candidates) == 4 and bars >= 2
        and any(singing_rows(candidates, lyrics, row_only=True))
    )
    mixed_four = (
        four and origins[0] != request.left and origins.count(request.left) == 3
        and shared_measure_durations_match(candidates, ignore_dsb_placeholders=True)
    )

    def opening_grace(item: LayoutEvent) -> int:
        markers = request.grace_raw_by_voice.get(item.voice, {})
        return grace_marker_width(markers.get(item.event.index, ""))

    grace_width = first_onset_grace_width(
        request.left, origins, tuple(opening_grace(row[0]) for row in candidates),
    )
    grace_anchor = four and grace_width > 0 and shared_measure_durations_match(candidates)
    if mixed and not (mixed_four or grace_anchor):
        common = {
            v: lines
            for v, lines in rows_by_voice.items()
            if all(r[0].x == request.left for r in lines.values())
        }
        if singing.intersection(common):
            rows_by_voice = common
    voice_rows = tuple(list(rows_by_voice[v].values()) for v in sorted(rows_by_voice))
    sizes = sorted(map(len, voice_rows))
    leading = sizes == [1, 2]
    merged = sizes == [1, 1, 2]
    rows = (
        [r for group in voice_rows for r in group] if merged else [group[0] for group in voice_rows]
    )
    if (
        sizes
        and sizes[-1] > 1
        and (not (leading or merged) or not shared_measure_durations_match(rows))
    ):
        return None
    if (
        mixed
        and not grace_anchor
        and len({shared_row_rhythm_signature(row) for row in rows}) == 1
        and not any("'p:" in item.event.code for row in rows for item in row)
    ):
        return None
    active = set(rows_by_voice)
    return SharedSystemAdmission(
        rows=tuple(rows),
        voice_rows=voice_rows,
        lyric_text_by_voice=_freeze(lyrics, active),
        lyric_gap_by_voice=_freeze(request.lyric_gap_by_voice, active),
        grace_raw_by_voice=_freeze(request.grace_raw_by_voice),
        allows_two_voice_unequal_slot_grid=unequal,
        uses_mixed_note_origins=mixed,
        mixed_origin_four_voice_grid=mixed_four,
        uses_shared_first_onset_grace_anchor=grace_anchor,
        first_onset_grace_anchor_width=grace_width,
        uses_merged_four_row_grid=merged,
        uses_leading_two_voice_grid=leading,
    )


__all__ = ["admit_shared_system"]

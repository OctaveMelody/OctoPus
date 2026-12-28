"""Trailing DSB response reserve reconciliation."""

from __future__ import annotations

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent
from ..profiles import LegacyIntrinsicProfile
from ..rows.row_signatures import row_lyric_profiles
from ..streams import first_meter
from .dsb_union_common import _measure_groups
from .models import LyricTextByVoice

TRAILING_DSB_ANCHOR_RESERVE = 14.4


def apply_trailing_dsb_sustain_reserve(
    rows: list[list[LayoutEvent]],
    reconciled_widths: list[tuple[float, ...]],
    *,
    profiles: list[LegacyIntrinsicProfile],
    lyric_text_by_voice: LyricTextByVoice,
    time_sig: str,
) -> list[tuple[float, ...]]:
    """Insert the extension-owned reserve before a trailing DSB response.

    A plain two-measure temporary DSB sustain contributes a 14.4-unit reserve
    after its anchor. The 3/4 family owns that reserve alone and it is
    music-driven: every lyric arrangement of the same four-voice system
    (adjacent or interleaved verses) keeps it, so no lyric-row condition
    applies there. In the 2/4 interleaved-lyric family, the lyricless DSB row
    also preserves its two-sided accidental reserve before the response.
    """

    meter = first_meter(time_sig)
    if meter not in {(2, 4), (3, 4)} or len(rows) != 4:
        return reconciled_widths
    candidates = []
    for voice, row in enumerate(rows):
        anchors = [i for i, e in enumerate(row) if "&dsb_a" in e.event.code]
        if len(anchors) == 1:
            measures = _measure_groups(row[anchors[0] + 1 :])
            if len(measures) == 2 and all(
                _is_plain_dsb_sustain_measure(m, beats=meter[0]) for m in measures
            ):
                candidates.append((voice, anchors[0]))
    if len(candidates) != 1:
        return reconciled_widths
    voice, anchor = candidates[0]
    minimum = min(map(len, reconciled_widths), default=0)
    if anchor >= minimum:
        return reconciled_widths
    adjusted = [list(widths) for widths in reconciled_widths]
    if meter == (2, 4):
        singing = tuple(
            any(map(any, row_lyric_profiles(row, lyric_text_by_voice.get(row[0].voice, {}))))
            for row in rows
        )
        if singing != (True, False, True, False):
            return reconciled_widths
        row = rows[voice]
        accidentals = [
            i
            for i in range(1, min(anchor, len(row) - 2))
            if row[i].event.accidental is not None
            and row[i].event.duration_slashes == 0
            and row[i + 1].event.pitch == row[i].event.pitch
            and row[i + 1].event.accidental is None
            and row[i + 2].event.kind == MusicTokenKind.BARLINE
        ]
        if len(accidentals) != 1 or accidentals[0] + 1 >= minimum:
            return reconciled_widths
        i = accidentals[0]
        intrinsic = profiles[voice].interval_widths
        lead = intrinsic[i - 1] - adjusted[voice][i - 1]
        excess = adjusted[voice][i] - intrinsic[i]
        if lead <= 0 or excess <= 0:
            return reconciled_widths
        for widths in adjusted:
            widths[i - 1] += lead
            widths[i] -= excess
            widths[i + 1] += lead + excess
    for widths in adjusted:
        widths[anchor] += TRAILING_DSB_ANCHOR_RESERVE
    return [tuple(widths) for widths in adjusted]


def _is_plain_dsb_sustain_measure(measure: list[LayoutEvent], *, beats: int) -> bool:
    return (
        len(measure) == beats + 1
        and measure[0].event.kind in {MusicTokenKind.NOTE, MusicTokenKind.RHYTHM_NOTE}
        and all(item.event.kind == MusicTokenKind.EXTENSION for item in measure[1:beats])
        and measure[beats].event.kind == MusicTokenKind.BARLINE
        and measure[beats].block == "dsb-tail"
    )


__all__ = ["apply_trailing_dsb_sustain_reserve"]

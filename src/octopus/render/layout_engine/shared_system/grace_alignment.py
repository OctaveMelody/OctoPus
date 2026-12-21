"""Onset alignment for host-local shared grace reserves."""

from __future__ import annotations

from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ..rows.row_signatures import row_event_onsets
from .models import SharedProjectionPlan


def align_host_local_grace_measure_onsets(plan: SharedProjectionPlan) -> None:
    """Align a grace host's measure across voices by exact rhythmic onset."""

    if not plan.grace_timeline:
        return
    rows = plan.request.rows
    timelines = [list(zip(row, row_event_onsets(row), strict=True)) for row in rows]
    bar = MusicTokenKind.BARLINE
    for reserve in plan.grace_timeline:
        if not reserve.expires_in_host_voice or len(reserve.host_voices) != 1:
            continue
        host = next((line for line in timelines
                     if line and line[0][0].voice in reserve.host_voices), None)
        if host is None:
            continue
        start = max(
            (t for i, t in host if i.event.kind == bar and t < reserve.onset),
            default=Fraction(),
        )
        columns = {t: i for i, t in host if i.event.kind != bar and start <= t < reserve.expiry}
        for line in timelines:
            if line is not host:
                for item, onset in line:
                    if item.event.kind != bar and onset in columns:
                        item.x = columns[onset].x


__all__ = ["align_host_local_grace_measure_onsets"]

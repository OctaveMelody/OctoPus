"""Interval projection and ordered row placement."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from math import fsum
from typing import Literal

from ...core.layout_types import LayoutEvent


def place_row(row: list[LayoutEvent], positions: Iterable[float], scale: float, kind: str) -> None:
    """Consume final coordinates in event order, preserving projection provenance."""
    for item, x in zip(row, positions, strict=True):
        item.x = x
        item.projection_scale = scale
        item.projection_kind = kind


PrefixSumMode = Literal["compensated", "legacy"]


def project_interval_prefix(
    interval_widths: Sequence[float],
    *,
    origin: float,
    scale: float,
    start: int,
    end: int,
    summation: PrefixSumMode,
) -> float:
    """Project one width prefix while preserving the requested summation semantics."""

    if not 0 <= start <= end <= len(interval_widths):
        raise ValueError("projection prefix must be an ordered in-bounds slice")
    widths = interval_widths[start:end]
    prefix = fsum(widths) if summation == "compensated" else sum(widths)
    return origin + prefix * scale


__all__ = ["PrefixSumMode", "place_row", "project_interval_prefix"]

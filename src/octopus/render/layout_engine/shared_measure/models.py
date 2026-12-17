"""Shared measure interval slice."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MeasureSlice:
    """One voice's interval-width slice for a shared measure."""

    start: int
    end: int
    widths: tuple[float, ...]

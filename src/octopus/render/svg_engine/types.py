"""Typed intermediate values shared by SVG rendering stages."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..core.elements import SvgElement


@dataclass(frozen=True, slots=True)
class GraceRenderPlan:
    by_host: Mapping[tuple[int, int, int], tuple[SvgElement, ...]]
    defs: Mapping[str, str]

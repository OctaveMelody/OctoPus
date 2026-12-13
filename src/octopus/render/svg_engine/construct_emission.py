"""Order semantic constructs before voice replay."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from ..core.layout_types import LayoutConstruct, LayoutPage
from .slur_style import slur_uses_path


class ConstructEmissionKind(StrEnum):
    """Geometry family selected by the normalized construct configuration."""

    PATH = "path"
    ENDPOINT = "endpoint"


@dataclass(frozen=True, slots=True)
class ConstructEmission:
    """One ordinary late-stream construct occurrence."""

    construct: LayoutConstruct
    emission_kind: ConstructEmissionKind
    ordinal: int

    @property
    def construct_id(self) -> str:
        return construct_identity(self.construct)


@dataclass(frozen=True, slots=True)
class ConstructEmissionPlan:
    """Immutable ordinary construct stream in source/layout order."""

    late: tuple[ConstructEmission, ...]

    @property
    def construct_ids(self) -> tuple[str, ...]:
        return tuple(item.construct_id for item in self.late)


def construct_identity(construct: LayoutConstruct) -> str:
    """Return a stable identity without page or source-file provenance."""

    if construct.construct_id:
        return construct.construct_id
    logical_start = (
        construct.logical_start if construct.logical_start is not None else construct.start
    )
    logical_end = construct.logical_end if construct.logical_end is not None else construct.end
    return ":".join(
        (
            construct.kind,
            construct.source_kind or "",
            str(logical_start.event.index),
            str(logical_end.event.index),
            str(logical_start.event.span.start.line),
        )
    )


def late_construct_emission_plan(
    layout: LayoutPage,
    *,
    constructs: Sequence[LayoutConstruct] | None = None,
) -> ConstructEmissionPlan:
    """Plan late constructs, correcting only verified shared-end tie pairs.

    ``constructs`` lets rendering consume resolved construct copies while
    keeping the original layout as the stable source of all other page data.
    Existing callers omit it and use the layout-backed stream. Source ordinals
    remain provenance even when a pair's emission order changes.
    """

    emissions: list[ConstructEmission] = []
    source_constructs = layout.constructs if constructs is None else constructs
    for ordinal, construct in enumerate(source_constructs):
        if construct.kind in {"block", "ending"}:
            continue
        emission_kind = _emission_kind(construct)
        emissions.append(ConstructEmission(construct, emission_kind, ordinal))
    return ConstructEmissionPlan(_order_shared_end_ties(emissions, source_constructs))


def _order_shared_end_ties(
    emissions: Sequence[ConstructEmission],
    constructs: Sequence[LayoutConstruct],
) -> tuple[ConstructEmission, ...]:
    """Emit a root tie before its sole later-start, shared-end child.

    Normalization records closing-token order (child first). The reference
    paints these adjacent depth-two path ties in start order. Keep all other
    topology and existing replay multiplicity untouched; see the E3a controls.
    """
    child_counts = Counter(c.semantic_parent_id for c in constructs if c.semantic_parent_id)
    ordered = list(emissions)
    index = 0
    while index + 1 < len(ordered):
        child_emission, parent_emission = ordered[index : index + 2]
        child, parent = child_emission.construct, parent_emission.construct
        endpoints = (parent.start, parent.end, child.start, child.end)
        same_row = len({(e.page_index, e.voice, e.line) for e in endpoints}) == 1
        if (
            parent_emission.ordinal == child_emission.ordinal + 1
            and child_emission.emission_kind
            == parent_emission.emission_kind
            == ConstructEmissionKind.PATH
            and child.kind == parent.kind == "slur"
            and child.source_kind == parent.source_kind == "tie"
            and parent.construct_id is not None
            and child.construct_id is not None
            and child.semantic_parent_id == parent.construct_id
            and parent.semantic_parent_id is None
            and child_counts[parent.construct_id] == 1
            and child_counts[child.construct_id] == 0
            and not any(
                c.visual_only
                or c.visual_start_event_index is not None
                or c.visual_end_event_index is not None
                for c in (parent, child)
            )
            and same_row
            and parent.start.event.index < child.start.event.index < child.end.event.index
            and parent.end.event.index == child.end.event.index
        ):
            ordered[index : index + 2] = (parent_emission, child_emission)
            index += 2
        else:
            index += 1
    return tuple(ordered)


def _emission_kind(construct: LayoutConstruct) -> ConstructEmissionKind:
    if construct.kind in {"slur", "tie"}:
        return (
            ConstructEmissionKind.PATH
            if slur_uses_path(construct)
            else ConstructEmissionKind.ENDPOINT
        )
    return (
        ConstructEmissionKind.ENDPOINT
        if construct.lianyinxian_type == "2"
        else ConstructEmissionKind.PATH
    )


__all__ = [
    "ConstructEmission",
    "ConstructEmissionKind",
    "ConstructEmissionPlan",
    "construct_identity",
    "late_construct_emission_plan",
]

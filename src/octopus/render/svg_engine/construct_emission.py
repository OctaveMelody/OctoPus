"""Order semantic constructs before voice replay."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from itertools import pairwise

from ..core.layout_types import LayoutConstruct
from .slur_style import slur_uses_path


def late_constructs(constructs: Sequence[LayoutConstruct]) -> list[LayoutConstruct]:
    """Order adjacent shared-end path ties before replay without changing the layout."""
    child_counts = Counter(c.semantic_parent_id for c in constructs if c.semantic_parent_id)
    ordered = list(constructs)
    for index, (child, parent) in enumerate(pairwise(constructs)):
        endpoints = (parent.start, parent.end, child.start, child.end)
        same_row = len({(e.page_index, e.voice, e.line) for e in endpoints}) == 1
        if (
            child.kind == parent.kind == "slur"
            and slur_uses_path(child) and slur_uses_path(parent)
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
            ordered[index], ordered[index + 1] = parent, child
    return [c for c in ordered if c.kind not in {"block", "ending"}]

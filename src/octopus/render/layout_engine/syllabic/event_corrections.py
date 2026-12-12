"""Post-prefix syllabic event corrections in compatibility order.

Only unit-scale transfers remain here (decoded reference geometry of up to
20 natural units). The adjacent-float (ULP) serialization corrections that
used to live in this module were retired under the 1e-6 acceptance rule
(owner decision 2026-09-07, item 22): they moved coordinates by a handful of
representable floats at most, which the policy counts as equal.
"""

from __future__ import annotations

from .models import SyllabicProjectionPlan


def apply_semantic_corrections(plan: SyllabicProjectionPlan, index: int) -> None:
    request = plan.request
    row, scale = request.row, plan.scale
    item = row[index]
    lyrics = plan.lyrics
    if index in plan.borrowed_positions:
        item.x -= 9.0 * scale
    elif request.uses_numbered_cjk_verse_label and index == len(row) - 2:
        item.x += 20.0 * scale
    elif (
        request.localizes_cross_row_hook_opener
        and "zkh" in item.event.decorations
        or plan.compact_terminal
        and index == len(row) - 6
    ):
        item.x += 9.0 * scale
    elif plan.compact_terminal and index == len(row) - 2:
        item.x -= 9.0 * scale
    elif (
        plan.dotted_tail
        and len(lyrics[index]) == 2
        and all(lyrics[index])
        and index + 2 < len(row)
        and item.event.duration_slashes == 1
        and row[index + 1].event.duration_slashes == 2
        and row[index + 2].event.duration_slashes == 2
        and "(" not in row[index + 1].event.code
        and ")" not in row[index + 2].event.code
        and all(lyrics[index + 1])
        and lyrics[index + 2]
        and not all(lyrics[index + 2])
    ):
        item.x += 9.0 * scale


__all__ = ["apply_semantic_corrections"]

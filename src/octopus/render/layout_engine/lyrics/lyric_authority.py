"""Single-lyric-authority width projection across parallel rows."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ...core.layout_types import GEOMETRY_EPSILON, LayoutEvent
from ..duration_partition import partition_shared_measure_widths_by_duration
from ..profiles import LegacyIntrinsicProfile
from ..rows.row_signatures import row_lyric_profiles
from ..shared_measure.slicing import measure_barline_indices, measure_spans, timed_intervals


def reconcile_single_lyric_authority_grid(
    rows: Sequence[Sequence[LayoutEvent]],
    profiles: Sequence[LegacyIntrinsicProfile],
    *,
    lyric_profile_index: int,
    lyric_text_by_event: Mapping[tuple[int, int], Sequence[str]],
) -> list[tuple[float, ...]] | None:
    spans = [measure_spans(bars) for bars in measure_barline_indices(rows)]
    if not spans or len({len(row) for row in spans}) != 1:
        return None

    authority_row = rows[lyric_profile_index]
    authority_widths = list(profiles[lyric_profile_index].interval_widths)
    authority_texts = row_lyric_profiles(
        authority_row[: len(authority_widths)], lyric_text_by_event
    )
    next_short = False
    for i in reversed(range(len(authority_texts))):
        texts = authority_texts[i]
        if next_short and any(text.endswith(",") and len(text) >= 4 for text in texts):
            authority_widths[i] += 10.0
        if any(texts):
            next_short = any(len(text) < 3 for text in texts if text)

    for measure in zip(*spans, strict=True):
        timed = [timed_intervals(row, span) for row, span in zip(rows, measure, strict=True)]
        others = [
            (beat, rows[i][index].event)
            for i, voice in enumerate(timed)
            if i != lyric_profile_index
            for beat, _, index in voice
        ]
        for start, end, event_index in timed[lyric_profile_index]:
            inserted_events = [event for beat, event in others if start < beat < end]
            if not inserted_events or event_index >= len(authority_widths):
                continue
            texts = authority_texts[event_index]
            has_long_ascii = any(
                sum(character.isascii() for character in text) >= 3 for text in texts
            )
            authority_widths[event_index] += (
                25.2
                if any(inserted.accidental is not None for inserted in inserted_events)
                else 18.0
                if has_long_ascii
                else 27.0
            )

    result: list[tuple[float, ...]] = []
    for voice_index, row in enumerate(rows):
        projected = list(profiles[voice_index].interval_widths)
        for source, part in zip(spans[lyric_profile_index], spans[voice_index], strict=True):
            target_items = authority_row[source]
            current_items = row[part]
            replacement = partition_shared_measure_widths_by_duration(
                authority_widths[source],
                projected[part],
                target_items,
                current_items,
                allow_current_rests=True,
                allow_partial_boundaries=True,
                prefer_leading_deficit=True,
            )
            if replacement is None:
                return None
            if len(current_items) == len(target_items) + 1 and len(replacement) >= 2:
                terminal_cap = profiles[voice_index].raw_terminal_width
                terminal_excess = replacement[-1] - terminal_cap
                if terminal_excess > GEOMETRY_EPSILON:
                    replacement[-2] += terminal_excess
                    replacement[-1] = terminal_cap
            for item_offset, item in enumerate(current_items):
                if (
                    voice_index != lyric_profile_index
                    and item.event.accidental == "#"
                    and 0 < item_offset < len(replacement)
                    and replacement[item_offset] >= 14.0
                ):
                    replacement[item_offset - 1] += 14.0
                    replacement[item_offset] -= 14.0
            projected[part] = replacement
        result.append(tuple(projected))
    return result


__all__ = ["reconcile_single_lyric_authority_grid"]

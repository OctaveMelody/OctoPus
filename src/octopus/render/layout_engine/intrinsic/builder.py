"""Build the ordered intrinsic-width profile for one syllabic row."""

from __future__ import annotations

from collections.abc import Mapping
from fractions import Fraction

from ....parser.ast import MusicTokenKind
from ...core.layout_types import LayoutEvent, PageMetrics
from ...core.lyric_text import has_single_cjk_lyric_anchor, is_wide
from ...core.source_timing import duration_marker_in_event
from ..duration_groups import duration_group_positions
from ..hidden.hidden_streams import event_duration_fraction
from ..profiles import LegacyIntrinsicProfile
from ..rows.row_signatures import RowLyrics, row_lyric_profiles
from . import profile, terminal
from .widths import IntrinsicWidthContext, assemble_intrinsic_widths


def build_legacy_intrinsic_profile(
    row: list[LayoutEvent],
    *,
    metrics: PageMetrics,
    left: float,
    lyric_text_by_event: Mapping[tuple[int, int], tuple[str, ...]],
    analysis: terminal.IntrinsicRow | None = None,
    compact_latin_bilingual: bool | None = None,
    shares_barline_columns: bool = False,
) -> LegacyIntrinsicProfile:
    """Compute row widths before shared reconciliation. Keep reserve transfers in order."""
    if analysis is None:
        hosts = row_lyric_profiles(row, lyric_text_by_event)
        analysis = terminal.IntrinsicRow(row, hosts, metrics.time_sig)
    lyrics, compound = analysis.lyrics, analysis.compound
    # Profile selection sees all voices. Latin clearance below is row-local.
    has_text, dual = profile.classify_intrinsic_lyric_flags(lyric_text_by_event)
    compact = compact_latin_bilingual
    if compact is None:
        compact = (
            metrics.note_start_x == 53.0 and metrics.lyric_size == 16
            and dual and not _has_wide_lyrics(lyric_text_by_event)
        )
    members, terminals = duration_group_positions(row, beat_duration=analysis.beat)
    terminals, hooks, splits = _group_spacing(row, members, terminals, lyrics, compound)
    context = IntrinsicWidthContext(
        duration_group_members=members,
        duration_group_terminals=terminals,
        lyric_size=metrics.lyric_size,
        uses_compact_latin_bilingual_profile=compact,
        uses_latin_dual_verse_clearance=analysis.latin_clearance,
        connector_split_positions=splits,
        left_hook_group_terminals=hooks,
        row_spanning_hooks=analysis.opens and analysis.closes,
        uses_compound_meter=compound,
        shares_barline_columns=shares_barline_columns,
    )
    widths, extension_release = assemble_intrinsic_widths(row, lyrics, context)
    pickup = profile.uses_pickup_second_ending_overlay(row)
    if pickup:
        widths[1] = 0.0
    for i in range(1, len(row) - 2):
        event, following = row[i].event, row[i + 1].event
        if (
            "(" in event.code and ")" in following.code
            and event.duration_slashes == following.duration_slashes
            and i + 1 in terminals and row[i - 1].event.accidental is not None
            and has_single_cjk_lyric_anchor(lyrics[i]) and not any(lyrics[i + 1])
        ):
            widths[i] -= 3.6
            widths[i + 1] += 3.6
    profile.apply_cjk_dual_verse_width_adjustments(
        widths, lyrics, lyric_size=metrics.lyric_size,
        enabled=dual and uses_cjk_grid(analysis.meter, metrics.note_start_x, lyric_text_by_event),
    )
    if len(row) > 1 and row[0].event.code.startswith("|z") and "zkh" in row[1].event.decorations:
        widths[0] += 9.0
    profile.apply_dsb_overlay_width_corrections(
        widths, row, lyrics, uses_compound_meter=compound,
        uses_latin_dual_verse_clearance=analysis.latin_clearance,
    )
    reserve = profile.apply_accidental_reserves(
        widths, row, lyrics, terminals, left=left, compound=compound, compact=compact,
    )
    final_bar_width, default = terminal.classify_terminal_profile_widths(
        row, analysis, left=left, note_start_x=metrics.note_start_x,
    )
    terminal_width = terminal.select_terminal_lyric_width(
        row, analysis, default_width=default,
        terminal_accidental_reserve=reserve,
        has_any_lyric_text=has_text, has_dual_verse=dual,
        left_hook_group_terminals=hooks,
    )
    adjustment = profile.source_shape_denominator_adjustment(
        row, uses_pickup_second_ending_overlay=pickup,
    ) + extension_release
    if analysis.compact_terminal:
        adjustment -= 9.0
    terminal_width += terminal.terminal_decoration_denominator_reserve(row)
    terminal_width += profile.apply_late_terminal_width_corrections(widths, row, analysis)
    return LegacyIntrinsicProfile(
        tuple(widths[:-1]), widths[-1], terminal_width, final_bar_width, adjustment,
    )


def _has_wide_lyrics(lyrics: Mapping[tuple[int, int], tuple[str, ...]]) -> bool:
    return any(is_wide(c) for texts in lyrics.values() for text in texts for c in text)


def uses_cjk_grid(
    meter: tuple[int, int] | None, note_start_x: float,
    lyrics: Mapping[tuple[int, int], tuple[str, ...]],
) -> bool:
    return meter == (4, 4) and note_start_x == 83.0 and _has_wide_lyrics(lyrics)


def _group_spacing(
    row: list[LayoutEvent], members: frozenset[int], terminals: frozenset[int],
    lyrics: RowLyrics, compound: bool,
) -> tuple[frozenset[int], frozenset[int], frozenset[int]]:
    """Resolve hook and connector positions within each measure, before width allocation."""
    effective = set(terminals)
    hooks: set[int] = set()
    splits: set[int] = set()
    positions: list[int] = []
    opening: int | None = None
    for i, item in enumerate(row):
        event = item.event
        if compound and opening is not None and "ykh" in event.decorations:
            # Suppress intermediate beat bumps only for a closed hook.
            effective.difference_update(range(opening + 1, i))
            opening = None
        if i in members:
            positions.append(i)
            if opening is None and "zkh" in event.decorations:
                opening = i
        if event.kind != MusicTokenKind.BARLINE and i + 1 < len(row):
            continue

        # Each left hook adds clearance to the first surviving terminal after it.
        pending = False
        for j in positions:
            if pending and j in effective:
                hooks.add(j)
                pending = False
            if "zkh" in row[j].event.decorations:
                pending = True
        if compound and len(positions) >= 6:
            anchors = tuple(text for j in positions for text in lyrics[j] if text)
            if len(anchors) >= len(positions) - 2 and has_single_cjk_lyric_anchor(anchors):
                durations = [event_duration_fraction(row[j].event) for j in positions]
                half = sum(durations, Fraction()) / 2
                elapsed = Fraction()
                for j, duration in zip(positions, durations, strict=True):
                    elapsed += duration
                    if elapsed >= half:
                        splits.add(j)
                        break
        positions.clear()
        opening = None

    eligible = members - effective - {0, len(row) - 1}
    for i in eligible:
        event, previous = row[i].event, row[i - 1].event
        if (
            event.duration_slashes == 1 and previous.duration_dots and not previous.duration_slashes
            and has_single_cjk_lyric_anchor(lyrics[i])
            and (event.duration_dots or not duration_marker_in_event(event, "~"))
        ):
            splits.add(i)
    return frozenset(effective), frozenset(hooks), frozenset(splits & eligible)


__all__ = ["build_legacy_intrinsic_profile"]

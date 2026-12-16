"""Page overflow projection applied after layout geometry is assembled."""

from __future__ import annotations

from ..core.layout_types import LayoutEvent, LayoutPage, LayoutVoiceCaption
from .profiles import PageFitProfile


def fit_page_height(layout: LayoutPage) -> None:
    """Project vertical positions when the completed page exceeds its bottom bound."""

    metrics = layout.metrics
    bottom_inset = max(metrics.margin_bottom, 44) if metrics.has_footer else metrics.margin_bottom
    bottom = float(metrics.height - bottom_inset)
    items: list[LayoutEvent | LayoutVoiceCaption] = [
        *layout.events, *layout.hidden_events, *layout.voice_captions,
    ]
    positions = [item.y for item in items]
    for brace in layout.voice_braces:
        positions.extend((brace.y_top, brace.y_bottom))
    # Preserve the actual first row on continuation pages and after leading clearances.
    profile = PageFitProfile(
        bottom=bottom,
        start=min(positions, default=float(metrics.music_start_y)),
        lyric_tolerance=0.0 if metrics.has_footer else float(metrics.lyric_size),
        non_lyric_positions=tuple(positions),
        lyric_positions=tuple(lyric.y for lyric in layout.lyrics),
    )
    if profile.scale is None:
        return
    for item in items:
        item.y = profile.project_y(item.y)
    for lyric in layout.lyrics:
        lyric.y = profile.project_y(lyric.y)
    for brace in layout.voice_braces:
        brace.y_top = profile.project_y(brace.y_top)
        brace.y_bottom = profile.project_y(brace.y_bottom)


__all__ = ["fit_page_height"]

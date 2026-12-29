"""Shared page loading and raster stroke geometry."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from PIL import Image, ImageOps

from .components import Box, Component, connected_components

MAX_PAGE_PIXELS = 40_000_000


@dataclass(slots=True)
class _PageRaster:
    path: Path
    rgb: Image.Image | None = None


_current_page: ContextVar[_PageRaster | None] = ContextVar("_current_page", default=None)


@contextmanager
def page_raster(path: Path) -> Iterator[None]:
    """Share one lazy decode across passes, even when PDF pages reuse a filename."""
    page = _PageRaster(path)
    token = _current_page.set(page)
    try:
        yield
    finally:
        page.rgb = None
        _current_page.reset(token)


def page_rgb(path: Path) -> Image.Image:
    """Return the oriented page on white. Treat these shared pixels as read-only."""
    page = _current_page.get()
    if page is not None and page.path == path and page.rgb is not None:
        return page.rgb
    with Image.open(path) as source:
        if source.width * source.height > MAX_PAGE_PIXELS:
            raise ValueError("image exceeds the 40-million-pixel page limit")
        oriented = ImageOps.exif_transpose(source).convert("RGBA")
    white = Image.new("RGBA", oriented.size, "white")
    white.alpha_composite(oriented)
    rgb = white.convert("RGB")
    if page is not None and page.path == path:
        page.rgb = rgb
    return rgb


def read_page(path: Path) -> Image.Image:
    return page_rgb(path).convert("L")


def score_components(
    gray: Image.Image, excluded: tuple[Box, ...],
) -> list[Component]:
    return [
        component for component in connected_components(gray)
        if not any(
            left <= (component.box[0] + component.box[2]) / 2 <= right
            and top <= component.center_y <= bottom
            for left, top, right, bottom in excluded
        )
    ]


def vertical_bend(component: Component, gray: Image.Image) -> float | None:
    """Measure a vertical stroke's middle against its two ends, preserving scan tilt."""
    pixels = gray.load()
    assert pixels is not None
    left, top, right, _ = component.box
    centers = []
    for start, end in ((0.0, 0.2), (0.4, 0.6), (0.8, 1.0)):
        xs = [x for y in range(top + round(component.height * start),
                              top + round(component.height * end))
              for x in range(left, right) if cast(int, pixels[x, y]) < 160]
        if not xs:
            return None
        centers.append(sum(xs) / len(xs))
    return centers[1] - (centers[0] + centers[2]) / 2

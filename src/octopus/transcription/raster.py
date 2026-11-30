"""Shared page loading and raster stroke geometry."""

from pathlib import Path
from typing import cast

from PIL import Image, ImageOps

from .components import Box, Component, connected_components

MAX_PAGE_PIXELS = 40_000_000


def read_page(path: Path) -> Image.Image:
    with Image.open(path) as source:
        if source.width * source.height > MAX_PAGE_PIXELS:
            raise ValueError("image exceeds the 40-million-pixel page limit")
        oriented = ImageOps.exif_transpose(source).convert("RGBA")
    white = Image.new("RGBA", oriented.size, "white")
    white.alpha_composite(oriented)
    return white.convert("L")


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

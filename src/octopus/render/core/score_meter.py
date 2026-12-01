"""Resolve score-level meter declarations in source order."""

from octopus.normalization.types import ScoreModel


def meter_before_line(model: ScoreModel, line: int | None) -> tuple[int, str]:
    return next(
        (
            (header.span.start.line, header.value)
            for header in reversed(model.headers)
            if header.prefix == "P" and (line is None or header.span.start.line < line)
        ),
        (0, ""),
    )


def opening_meter(model: ScoreModel) -> tuple[int, str]:
    first_music_line = next(
        (
            line
            for page in model.pages
            for system in page.systems
            for line in system.music_line_numbers
        ),
        None,
    )
    return meter_before_line(model, first_music_line)

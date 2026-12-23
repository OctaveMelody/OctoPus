"""Elementary JPS duration and meter notation helpers shared by pipeline stages."""

from __future__ import annotations

from fractions import Fraction


def written_duration(duration_dots: int, duration_slashes: int) -> Fraction:
    """Return the unmodified written duration implied by dots and slashes."""
    return Fraction(
        2 ** (duration_dots + 1) - 1,
        2 ** (duration_slashes + duration_dots),
    )


def meter_parts(
    numerator_text: str,
    denominator_text: str,
    *,
    max_digits: int | None = None,
    require_positive: bool = False,
) -> tuple[int, int] | None:
    """Parse a `numerator/denominator` pair while preserving caller limits."""
    numerator_text = numerator_text.strip()
    denominator_text = denominator_text.strip()
    if max_digits is not None and (
        not numerator_text.isdigit()
        or not denominator_text.isdigit()
        or len(numerator_text) > max_digits
        or len(denominator_text) > max_digits
    ):
        return None
    try:
        numerator = int(numerator_text)
        denominator = int(denominator_text)
    except (TypeError, ValueError):
        return None
    if require_positive and (numerator <= 0 or denominator <= 0):
        return None
    return numerator, denominator


def meter_quarter_beats(numerator: int, denominator: int) -> Fraction | None:
    """Convert a meter fraction to quarter-note beats; zero denominator is invalid."""
    if denominator == 0:
        return None
    return Fraction(numerator * 4, denominator)

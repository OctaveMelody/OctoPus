"""Fixed interval transitions in source-key order, measured in intrinsic units."""

from typing import NamedTuple


class MeasuredReserve(NamedTuple):
    label: str
    widths: tuple[tuple[float, float], ...]
    expected_delta: float
    skip_incompatible_widths: bool = False


BAR_PIN = (25.2, 25.2)
SENTINEL = (36.0, 27.0)
FIRST_ENDING = MeasuredReserve("hidden pickup", (SENTINEL,), -9.0)
PICKUPS = MeasuredReserve("hidden pickup", (BAR_PIN, BAR_PIN), 0.0)
SECOND_ENDING = MeasuredReserve("dotted second-ending", (BAR_PIN, SENTINEL), -9.0)
TEMPORARY = MeasuredReserve(
    "temporary-meter dotted", ((52.2, 43.2), (27.0, 36.0), (23.4, 25.2)), 1.8,
    skip_incompatible_widths=True,
)

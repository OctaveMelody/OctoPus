"""Fidelity targets: which layout authority a render request selects.

Two targets exist (``docs/policies/ACCEPTANCE_POLICY.md`` §1b, Tier B decisions D1-D3/D7):

``editor``
    The default. The editor-tuned ``layout_engine`` plus ``svg_engine`` path, accepted
    against the paired ``samples/svg_pages/`` markup by the R1 rules.

``upstream``
    The ``upstream_engine`` path, which reproduces the laws of the pinned
    ``jianpu-spec/bin/jps2svg.py`` oracle and is accepted on geometry (D1-A). It draws the
    ``b`` note family only (D3-A) and is selected per request, never by document identity.

This module owns the canonical vocabulary and the resolution rule so the switch cannot be
spelled differently at each call site, and so an unresolvable request fails loudly instead of
quietly falling back to the editor law.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, cast

FidelityTarget = Literal["editor", "upstream"]

FIDELITY_TARGETS: tuple[FidelityTarget, ...] = ("editor", "upstream")

DEFAULT_FIDELITY_TARGET: FidelityTarget = "editor"

FIDELITY_TARGET_KEY = "fidelity_target"
"""The request/page-config name of the switch (D2-A: the default stays ``editor``)."""


def resolve_fidelity_target(value: Any, *, origin: str = FIDELITY_TARGET_KEY) -> FidelityTarget:
    """Canonicalize one requested fidelity target; ``None`` means "not requested".

    Values are matched case- and whitespace-insensitively against the canonical
    vocabulary. Anything else raises, naming what it was given and where it came from: a
    typo in a request must not silently render with the editor law.
    """
    if value is None:
        return DEFAULT_FIDELITY_TARGET
    if isinstance(value, str):
        candidate = value.strip().casefold()
        if candidate in FIDELITY_TARGETS:
            return cast(FidelityTarget, candidate)
    raise ValueError(
        f"Unknown {origin}: {value!r} (expected one of: {', '.join(FIDELITY_TARGETS)})"
    )


def resolve_request_fidelity_target(
    page_config: Mapping[str, Any] | None,
    requested: Any = None,
) -> FidelityTarget:
    """Resolve the target for one render request: argument, then request config, then default.

    An explicit call argument wins over ``model.page_config`` so a batch or census tool can
    select a target without rewriting the score model, while a request-level
    ``page_config["fidelity_target"]`` reaches the exporters and the engine ops unchanged.
    """
    if requested is not None:
        return resolve_fidelity_target(requested)
    config = page_config if isinstance(page_config, Mapping) else {}
    return resolve_fidelity_target(
        config.get(FIDELITY_TARGET_KEY),
        origin=f"page_config[{FIDELITY_TARGET_KEY!r}]",
    )

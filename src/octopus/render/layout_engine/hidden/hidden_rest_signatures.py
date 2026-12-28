"""Semantic hidden-rest row shapes used by reconciliation."""

from __future__ import annotations

from octopus.normalization.types import MusicEvent
from octopus.parser.ast import MusicTokenKind

_KIND_CODES = {
    MusicTokenKind.NOTE: "N",
    MusicTokenKind.REST: "R",
    MusicTokenKind.HIDDEN_REST: "H",
    MusicTokenKind.RHYTHM_NOTE: "Y",
}

def event_shape(event: MusicEvent) -> str:
    """Return pitch/decor-independent rhythm and construct topology."""
    if event.index < 0 and event.kind == MusicTokenKind.BARLINE:
        return "T"
    if event.kind == MusicTokenKind.BARLINE:
        return "B" + event.code[1:]
    roles = sorted(
        {
            ":".join(part for part in role.split(":")[1:] if not part.isdigit())
            for role in event.construct_roles
        }
    )
    role_suffix = "".join(f"@{role}" for role in roles)
    if event.kind == MusicTokenKind.EXTENSION:
        return "E" + role_suffix
    kind = _KIND_CODES.get(event.kind, event.kind.value[:1].upper())
    return (
        kind
        + "s" * event.duration_slashes
        + "d" * event.duration_dots
        + "(" * event.code.count("(")
        + ")" * event.code.count(")")
        + role_suffix
    )


# Factor repeated phrases without changing the bar ordinal or construct roles.
# These are exact event shapes, including authored and generated barlines.
_REST_ENTRY = ("Rs", "Ns", "Ns(@slur:start", "Ns)@slur:end")
_QUARTER_SLUR = ("N(@slur:start", "N@slur:inside", "N@slur:inside", "B")
_TIED_CLOSING_PHRASE = (
    *_QUARTER_SLUR,
    "N(@slur:inside@tie:start", "E@slur:inside@tie:inside", "E@slur:inside@tie:inside",
    "Ns))@slur:end@tie:end", "T",
)
_SUSTAIN_PHRASE = (
    "Ns", "Ns", "Ns(@slur:start", "Ns)@slur:end", "N", "E", "B",
    "Ns", "N", "Ns", "N", "N", "B",
    "N", "E", "E", "R", "B",
    "R", "Nsd", "Nss",
)


_HIDDEN_REST_ROW_SIGNATURES: frozenset[tuple[int, tuple[str, ...]]] = frozenset(
    {
        # Both responses repeat the entry and pad both the written and closing bars.
        *((bar, ("Rs", "B", *_REST_ENTRY, *answer, "B", *_REST_ENTRY, "Nd", "T"))
          for bar in (2, 3)
          for answer in (("N(@slur:start", "N)@slur:end"), ("Ns", "E"))),
        (2, ("Rs", "B", "R", *_TIED_CLOSING_PHRASE)),
        (2, ("Rs", "B", "R@annotation:host", *_TIED_CLOSING_PHRASE)),
        (2, (
            "Rs", "B", "R@annotation:host", *_QUARTER_SLUR,
            "Nd@slur:inside", "Ns@slur:inside", "N(@slur:inside@tie:start",
            "Ns))@slur:end@tie:end", "T",
        )),
        (3, (
            "Nss", "Nss", "B",
            "Nsd", "Nss", "Ns", "Nss", "Nss(@tie:start", "Nss)@tie:end", "Ns", "Nss(@tie:start",
            "Nss)@tie:end", "Nsd", "B",
            "Ns", "Nss", "Nss", "Nss", "Ns(@slur:start", "Nss)@slur:end", "Nd", "T",
        )),
        (4, (
            *_SUSTAIN_PHRASE,
            "N(@tie:start", "E@tie:inside", "B",
            "Ns)@tie:end", "Ns", "Nsd", "Nss", "N", "E", "B",
        )),
        (5, (
            "Nd", "Nd", "B",
            "Nd(@tie:start", "Nd()@tie:inside", "B",
            "Nd)@tie:end", "N", "Ns", "B",
            "N", "Ns", "N", "Ns(@tie:start", "B",
            "Nd)@tie:end", "R", "Ns", "B",
            "Nd", "N", "Ns", "B",
        )),
        (5, (
            "Ns", "Ns", "Ns(@slur:start", "Ns)@slur:end", "N", "E", "B",
            *_SUSTAIN_PHRASE,
            "N(", "E", "B",
        )),
    }
)


__all__ = ["_HIDDEN_REST_ROW_SIGNATURES", "event_shape"]

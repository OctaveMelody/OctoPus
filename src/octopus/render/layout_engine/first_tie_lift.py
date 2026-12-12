"""Reference-derived lift for a row's first tie after a stale-group line.

The reference engraver keeps its group parser in an open state when a music
line ends with exactly one more unquoted opening paren than closing paren.
When that happens on a *numbered* voice line of a multi-voice score, the next
rendered row's first path-form pair curve is seated above its natural lane;
every later curve on that row keeps the natural lane.

Corpus-verified 2026-08 (oracle probe series recorded in
docs/SLICE_HISTORY.md, item 2).  The trigger line must satisfy all of:

1. the score defines at least two distinct numbered voice labels (``Q1``,
   ``Q2``, ...); solo scores with a plain ``Q:`` line never trigger, even
   for identical line content;
2. the line itself carries a numbered label;
3. its unquoted paren count is exactly one open-heavy (the stale group);
4. the stale span — from the last unmatched opening paren to end of line —
   contains at least one complete closed paren group; a bare dangling group
   with only notes or rests inside never triggers;
5. the first unquoted token after the label is not a bare ``(`` and does not
   start with a barline (continuation fragments such as ``Q3"T":  ( |* ...``
   or ``Q4:  |/ ...`` are excluded).

The lift amount is eight pixels plus three per octave of the lifted curve's
highest note: octave-zero curves rise from gap 16 to 24, octave-one curves
from 21 to 32 (Grandmas-Penghu-Bay p1).  The previous flat eight-pixel rule
with its "no barline after the opening paren" clause was a strict subset of
this one; that clause is what blocked Grandmas-Penghu-Bay and
The-World-Gave-Me p2, while conditions 1, 4, and 5 keep every currently
passing page on its natural lane.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from functools import lru_cache
from itertools import pairwise

from ...model.model_normalize import ScoreModel
from ..core.layout_types import LayoutPage

_VOICE_LABEL_RE = re.compile(r'^\s*#?\s*(Q\d*)\s*(?:"[^"]*")?\s*:')


def first_tie_lift_amount(octave: int) -> float:
    """Return the negative lane lift for a first tie at the given octave."""

    return -(8.0 + 3.0 * max(octave, 0))


def _unquoted(text: str) -> str:
    """Keep quoted whitespace and parentheses opaque, including an unclosed quote."""
    return re.sub(r'"([^"]*)"?', lambda m: "\0" * len(m[1]), text)


def _voice_label(text: str) -> str | None:
    match = _VOICE_LABEL_RE.match(text)
    return match.group(1) if match else None


def _stale_span(body: str) -> bool:
    """One unmatched opener must enclose a completed group, without an orphan closer."""
    tokens = body.split(maxsplit=1)
    if not tokens or tokens[0] == "(" or tokens[0].startswith("|"):
        return False
    depth = 0
    nested = False
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
            # A closure outside the final open group cannot trigger a lift.
            nested = depth > 0
    return depth == 1 and nested


def stale_group_lines(source_lines: Sequence[str]) -> frozenset[int]:
    """Only numbered voices in a multi-voice score can leave a stale group."""
    labels: set[str] = set()
    triggers: set[int] = set()
    for number, text in enumerate(source_lines, 1):
        match = _VOICE_LABEL_RE.match(text)
        if match and match[1] != "Q":
            labels.add(match[1])
            if _stale_span(_unquoted(text[match.end():])):
                triggers.add(number)
    return frozenset(triggers) if len(labels) >= 2 else frozenset()


def _labels_equivalent(a: str | None, b: str | None) -> bool:
    """Q and Q1 denote the same default voice."""
    return a is not None and (a == b or {a, b} <= {"Q", "Q1"})


def _block_pending_label(
    block_start: int, lines: Sequence[str], rendered_lines: set[int]
) -> str | None:
    """Only rendered lines can open or consume a pending voice (T/U/V/W/X/Y/Z/AA)."""
    pending = None
    for number, text in enumerate(lines, block_start + 1):
        if number not in rendered_lines:
            continue
        label = _voice_label(text)
        if label is None:
            continue
        body = _unquoted(text)
        net = body.count("(") - body.count(")")
        if net > 0:
            pending = label
        elif net < 0 or ("(" in body and not _labels_equivalent(label, pending)):
            pending = None
    return pending


@lru_cache(maxsize=256)
def _score_state(code: str) -> tuple[tuple[str, ...], frozenset[int], tuple[int, ...]]:
    """Index source lines by block once per score. Blank lines and directives separate blocks."""
    lines = tuple(code.split("\n"))
    blocks: list[int] = []
    block = 0
    separated = True
    for line in lines:
        text = line.strip()
        if not text or text.startswith("["):
            separated = True
        elif separated:
            block += 1
            separated = False
        blocks.append(block)
    return lines, stale_group_lines(lines), tuple(blocks)


def _lift_rows(
    model: ScoreModel, page_index: int, layout: LayoutPage, *, cross_only: bool
) -> frozenset[int]:
    """Use visible rows in drawing order, but scan each block's voices in source order."""
    if page_index >= len(model.pages):
        return frozenset()
    lines, triggers, blocks = _score_state(model.code)
    row_y: dict[int, float] = {}
    source: dict[int, int] = {}
    for item in layout.events:
        row_y.setdefault(item.line, item.y)
        number = item.event.span.start.line
        if 1 <= number <= len(lines) and lines[number - 1].lstrip().startswith(("Q", "#Q")):
            source.setdefault(item.line, number)

    rows = sorted(row_y, key=row_y.__getitem__)
    lifted: set[int] = set()
    if not cross_only:
        lifted.update(row for above, row in pairwise(rows) if source.get(above) in triggers)

    by_block: dict[int, list[int]] = {}
    for row in rows:
        if row in source:
            by_block.setdefault(blocks[source[row] - 1], []).append(row)
    # Only the immediately following block may receive a lift, even if a block
    # has no rendered rows. As before, attachment is local to the current page.
    for block, next_rows in by_block.items():
        previous = by_block.get(block - 1)
        if not previous or len(next_rows) < 2:
            continue
        numbers = {source[row] for row in previous}
        first = min(numbers) - 1
        pending = _block_pending_label(first, lines[first:max(numbers)], numbers)
        if _labels_equivalent(pending, _voice_label(lines[source[next_rows[0]] - 1])):
            lifted.add(next_rows[1])
    return frozenset(lifted)


def cross_system_stale_lift_rows(
    model: ScoreModel, page_index: int, layout: LayoutPage
) -> frozenset[int]:
    """Return only the lifts propagated from a preceding block."""
    return _lift_rows(model, page_index, layout, cross_only=True)


def plan_first_tie_lift_rows(
    model: ScoreModel, page_index: int, layout: LayoutPage
) -> frozenset[int]:
    """Lift adjacent rendered rows and second rows selected by cross-system propagation."""
    return _lift_rows(model, page_index, layout, cross_only=False)


__all__ = [
    "first_tie_lift_amount",
    "plan_first_tie_lift_rows",
    "stale_group_lines",
]

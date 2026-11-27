"""Shared KiCad copper-stack span handling for vias."""
from __future__ import annotations

from typing import Iterable, List, Set


def via_copper_layers(via_layers: Iterable[str] | None, copper_layers: List[str]) -> Set[str]:
    """Return the copper layers physically occupied by a via.

    KiCad commonly serializes a through via as only the two outer layers.
    Other two-layer definitions describe the actual endpoints (blind/buried),
    so the ordered stack is used to expand only the inclusive endpoint range.
    """
    stack = list(copper_layers)
    raw = [layer for layer in (via_layers or []) if layer in stack or layer == "*.Cu"]
    if not stack:
        stack = ["F.Cu", "B.Cu"]
    if not raw or "*.Cu" in raw:
        return set(stack)
    if len(raw) == 1:
        return {raw[0]}
    start, end = stack.index(raw[0]), stack.index(raw[-1])
    if start > end:
        start, end = end, start
    return set(stack[start : end + 1])

"""KiCad .kicad_pcb writer that preserves original board and appends routed tracks/vias."""
from __future__ import annotations

from typing import List

try:
    from app.pcb.parser import PCBParser, TrackSegment, Via
except ImportError:
    from backend.app.pcb.parser import PCBParser, TrackSegment, Via


def append_routes_to_kicad_pcb(
    original_text: str,
    tracks: List[TrackSegment],
    vias: List[Via],
) -> str:
    """Append generated tracks and vias to an existing .kicad_pcb S-expression."""
    lines: List[str] = []
    for tr in tracks:
        lines.append(
            f'  (segment (start {tr.x1_mm:.4f} {tr.y1_mm:.4f}) '
            f'(end {tr.x2_mm:.4f} {tr.y2_mm:.4f}) '
            f'(width {tr.width_mm:.4f}) (layer "{tr.layer}") '
            f'(net {tr.net_code}) (uuid "{tr.uuid}"))'
        )
    for via in vias:
        lyrs = " ".join(f'"{l}"' for l in via.layers)
        lines.append(
            f'  (via (at {via.x_mm:.4f} {via.y_mm:.4f}) '
            f'(size {via.size_mm:.4f}) (drill {via.drill_mm:.4f}) '
            f'(layers {lyrs}) (net {via.net_code}) (uuid "{via.uuid}"))'
        )

    insertion = "\n" + "\n".join(lines) + "\n"
    idx = original_text.rfind(")")
    if idx == -1:
        raise ValueError("Invalid .kicad_pcb: missing closing parenthesis")
    updated = original_text[:idx] + insertion + original_text[idx:]
    # Verify re-parseability
    PCBParser.from_string(updated, filename="routed.kicad_pcb")
    return updated

"""
KiCad PCB S-Expression Writer.
Safely produces a modified copy of a KiCad PCB file containing new routed tracks and vias
while preserving the original file as an immutable baseline.
"""
from __future__ import annotations
import uuid
from typing import List, Optional
try:
    from app.pcb.models import TrackSegment, Via
except ImportError:
    from backend.app.pcb.models import TrackSegment, Via


def generate_kicad_track_sexp(track: TrackSegment) -> str:
    """Generate S-expression for a track segment."""
    u = track.tstamp or str(uuid.uuid4())
    return (
        f'  (segment (start {track.start.x:.4f} {track.start.y:.4f}) '
        f'(end {track.end.x:.4f} {track.end.y:.4f}) '
        f'(width {track.width:.4f}) (layer "{track.layer}") (net {track.net_id}) '
        f'(tstamp "{u}"))'
    )


def generate_kicad_via_sexp(via: Via) -> str:
    """Generate S-expression for a via."""
    u = via.tstamp or str(uuid.uuid4())
    layers_str = " ".join(f'"{layer}"' for layer in via.layers)
    return (
        f'  (via (at {via.at.x:.4f} {via.at.y:.4f}) '
        f'(size {via.size:.4f}) (drill {via.drill:.4f}) '
        f'(layers {layers_str}) (net {via.net_id}) '
        f'(tstamp "{u}"))'
    )


def write_kicad_pcb_with_routes(
    original_file_path: str,
    output_file_path: str,
    new_tracks: List[TrackSegment],
    new_vias: List[Via],
    keep_existing_tracks: bool = False
) -> str:
    """
    Reads original KiCad PCB file without modifying it, strips previous segments/vias
    if requested, appends the newly routed tracks and vias, and writes to output_file_path.
    """
    with open(original_file_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    output_lines: List[str] = []
    in_segment = False
    in_via = False
    paren_depth = 0

    # Locate the closing parenthesis of the main (kicad_pcb ...)
    last_closing_index = -1
    for idx in range(len(lines) - 1, -1, -1):
        if ")" in lines[idx]:
            last_closing_index = idx
            break

    if last_closing_index == -1:
        last_closing_index = len(lines)

    for i in range(last_closing_index):
        line = lines[i]
        stripped = line.strip()

        if not keep_existing_tracks:
            # Filter out existing segment and via blocks
            if stripped.startswith("(segment"):
                if stripped.endswith(")"):
                    continue
                in_segment = True
                continue
            if stripped.startswith("(via"):
                if stripped.endswith(")"):
                    continue
                in_via = True
                continue

            if in_segment:
                if ")" in stripped:
                    in_segment = False
                continue
            if in_via:
                if ")" in stripped:
                    in_via = False
                continue

        output_lines.append(line)

    # Append new tracks
    output_lines.append("\n  ;; --- PCBai AI Auto-Routed Tracks ---\n")
    for trk in new_tracks:
        output_lines.append(generate_kicad_track_sexp(trk) + "\n")

    # Append new vias
    if new_vias:
        output_lines.append("\n  ;; --- PCBai AI Auto-Routed Vias ---\n")
        for via in new_vias:
            output_lines.append(generate_kicad_via_sexp(via) + "\n")

    # Close the root S-expression
    output_lines.append(")\n")

    with open(output_file_path, "w", encoding="utf-8") as f:
        f.writelines(output_lines)

    return output_file_path

"""
Placement Analyzer Module.
Analyzes component density, half-perimeter wire length (HPWL), and placement quality.
"""
from __future__ import annotations
import math
from typing import Dict, Any, List
from backend.app.pcb.parser import KiCadPCB


def analyze_placement(board: KiCadPCB) -> Dict[str, Any]:
    """
    Computes placement metrics including bounding box, HPWL, overlaps, and center of mass.
    """
    if not board.footprints:
        return {
            "hpwl_mm": 0.0,
            "density_score": 0.0,
            "component_overlaps": 0,
            "center_of_mass": {"x": 0.0, "y": 0.0}
        }

    # Center of mass
    avg_x = sum(fp.at.x for fp in board.footprints) / len(board.footprints)
    avg_y = sum(fp.at.y for fp in board.footprints) / len(board.footprints)

    # Calculate HPWL (Half-Perimeter Wire Length) for each multi-pin net
    total_hpwl = 0.0
    net_hpwls: Dict[str, float] = {}

    for nid, net in board.nets.items():
        if nid == 0:
            continue
        pad_pts = []
        for fp in board.footprints:
            for p in fp.pads:
                if p.net_id == nid:
                    pad_pts.append(p.at)

        if len(pad_pts) >= 2:
            xs = [pt.x for pt in pad_pts]
            ys = [pt.y for pt in pad_pts]
            hpwl = (max(xs) - min(xs)) + (max(ys) - min(ys))
            total_hpwl += hpwl
            net_hpwls[net.name] = round(hpwl, 2)

    # Component overlap check
    overlaps = 0
    num_fps = len(board.footprints)
    for i in range(num_fps):
        fp1 = board.footprints[i]
        for j in range(i + 1, num_fps):
            fp2 = board.footprints[j]
            # Simple bounding box distance threshold
            d = fp1.at.distance_to(fp2.at)
            if d < 1.0:  # Suspiciously close or overlapping
                overlaps += 1

    board_area = max(1.0, board.outline.width * board.outline.height)
    comp_area = sum(max(1.0, len(fp.pads) * 2.0) for fp in board.footprints)
    density_ratio = min(1.0, round(comp_area / board_area, 3))

    return {
        "hpwl_mm": round(total_hpwl, 3),
        "component_overlaps": overlaps,
        "density_ratio": density_ratio,
        "center_of_mass": {"x": round(avg_x, 3), "y": round(avg_y, 3)},
        "top_net_hpwls": dict(sorted(net_hpwls.items(), key=lambda x: x[1], reverse=True)[:5])
    }

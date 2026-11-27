"""
PCB Component Placement Analyzer and Wirelength Optimizer.

Analyzes component positioning, calculates Half-Perimeter Wire Length (HPWL),
detects component overlap/congestion, and provides layout suggestions.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

try:
    from app.pcb.parser import PCBBoard, Footprint
except ImportError:
    from backend.app.pcb.parser import PCBBoard, Footprint


@dataclass
class NetHPWL:
    net_code: int
    net_name: str
    pad_count: int
    hpwl_mm: float
    bbox: Tuple[float, float, float, float]  # min_x, min_y, max_x, max_y


@dataclass
class PlacementReport:
    total_components: int
    total_hpwl_mm: float
    congestion_score: float  # 0 to 100
    overlaps_detected: List[Dict[str, Any]] = field(default_factory=list)
    net_hpwls: List[NetHPWL] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)


class PlacementAnalyzer:
    """Analyzes and optimizes component placements."""

    @classmethod
    def analyze_board(cls, board: PCBBoard) -> PlacementReport:
        total_hpwl = 0.0
        net_hpwls: List[NetHPWL] = []

        # 1. Calculate HPWL per net
        for code, net in board.nets.items():
            if code == 0:
                continue
            pads = [p for p in board.pads if p.net_code == code]
            if len(pads) <= 1:
                continue

            xs = [p.x_mm for p in pads]
            ys = [p.y_mm for p in pads]
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            hpwl = (max_x - min_x) + (max_y - min_y)
            total_hpwl += hpwl

            net_hpwls.append(
                NetHPWL(
                    net_code=code,
                    net_name=net.name,
                    pad_count=len(pads),
                    hpwl_mm=round(hpwl, 2),
                    bbox=(round(min_x, 2), round(min_y, 2), round(max_x, 2), round(max_y, 2)),
                )
            )

        # Sort nets by longest wirelength first
        net_hpwls.sort(key=lambda n: n.hpwl_mm, reverse=True)

        # 2. Check component overlaps
        overlaps = []
        fps = board.footprints
        for i in range(len(fps)):
            f1 = fps[i]
            # Approximate footprint box (using pad bounds or +/- 3mm default)
            f1_pads = f1.pads
            if f1_pads:
                f1_min_x = min(p.x_mm - p.width_mm / 2 for p in f1_pads)
                f1_max_x = max(p.x_mm + p.width_mm / 2 for p in f1_pads)
                f1_min_y = min(p.y_mm - p.height_mm / 2 for p in f1_pads)
                f1_max_y = max(p.y_mm + p.height_mm / 2 for p in f1_pads)
            else:
                f1_min_x, f1_max_x = f1.x_mm - 2.5, f1.x_mm + 2.5
                f1_min_y, f1_max_y = f1.y_mm - 2.5, f1.y_mm + 2.5

            for j in range(i + 1, len(fps)):
                f2 = fps[j]
                if f1.layer != f2.layer:
                    continue  # Opposite sides of board

                f2_pads = f2.pads
                if f2_pads:
                    f2_min_x = min(p.x_mm - p.width_mm / 2 for p in f2_pads)
                    f2_max_x = max(p.x_mm + p.width_mm / 2 for p in f2_pads)
                    f2_min_y = min(p.y_mm - p.height_mm / 2 for p in f2_pads)
                    f2_max_y = max(p.y_mm + p.height_mm / 2 for p in f2_pads)
                else:
                    f2_min_x, f2_max_x = f2.x_mm - 2.5, f2.x_mm + 2.5
                    f2_min_y, f2_max_y = f2.y_mm - 2.5, f2.y_mm + 2.5

                # Overlap check
                if (f1_min_x < f2_max_x and f1_max_x > f2_min_x and
                    f1_min_y < f2_max_y and f1_max_y > f2_min_y):
                    overlaps.append({
                        "comp1": f1.reference,
                        "comp2": f2.reference,
                        "layer": f1.layer,
                        "pos1": (f1.x_mm, f1.y_mm),
                        "pos2": (f2.x_mm, f2.y_mm),
                    })

        # 3. Congestion score
        board_area = max(1.0, board.boundary.width_mm * board.boundary.height_mm)
        density = len(board.pads) / board_area
        congestion_score = min(100.0, round(density * 25.0 + len(overlaps) * 15.0, 1))

        # 4. Actionable placement suggestions
        suggestions = []
        if overlaps:
            suggestions.append(f"Detected {len(overlaps)} component bounding box overlap(s). Increase spacing to prevent short circuits.")

        if net_hpwls:
            longest = net_hpwls[0]
            if longest.hpwl_mm > board.boundary.width_mm * 0.7:
                suggestions.append(
                    f"Net '{longest.net_name}' has high estimated wirelength ({longest.hpwl_mm} mm). Consider moving related components closer together."
                )

        if congestion_score > 60:
            suggestions.append("Board has high component density in central areas. Channel routing may require additional via transitions.")
        else:
            suggestions.append("Component density is within healthy routing limits.")

        return PlacementReport(
            total_components=len(board.footprints),
            total_hpwl_mm=round(total_hpwl, 2),
            congestion_score=congestion_score,
            overlaps_detected=overlaps,
            net_hpwls=net_hpwls[:10],
            suggestions=suggestions,
        )

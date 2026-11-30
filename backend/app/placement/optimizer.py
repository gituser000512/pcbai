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


@dataclass
class PlacementConstraints:
    locked_refs: Set[str] = field(default_factory=set)
    edge_margin_mm: float = 1.0
    min_spacing_mm: float = 0.5
    decoupling_pairs: List[Tuple[str, str]] = field(default_factory=list)  # (cap_ref, ic_ref)
    max_decoupling_dist_mm: float = 5.0


@dataclass
class PlacementAlternative:
    alternative_id: str
    strategy: str
    positions: Dict[str, Tuple[float, float]]  # ref -> (x_mm, y_mm)
    score: float
    hpwl_mm: float
    overlap_count: int
    boundary_violations: int
    decoupling_max_dist_mm: float


def _fp_bbox(fp: Any) -> Tuple[float, float, float, float]:
    if fp.pads:
        xs = [p.x_mm for p in fp.pads]
        ys = [p.y_mm for p in fp.pads]
        half_w = max(1.0, (max(xs) - min(xs)) / 2.0 + 0.5)
        half_h = max(1.0, (max(ys) - min(ys)) / 2.0 + 0.5)
    else:
        half_w, half_h = 1.5, 1.5
    return (fp.x_mm - half_w, fp.y_mm - half_h, fp.x_mm + half_w, fp.y_mm + half_h)


def _board_bounds_for_placement(board: Any) -> Tuple[float, float, float, float]:
    edge = getattr(board, "board_edge", None)
    if edge is not None and getattr(edge, "width", 0) > 0 and getattr(edge, "height", 0) > 0:
        return (edge.min_x, edge.min_y, edge.max_x, edge.max_y)
    xs = [fp.x_mm for fp in board.footprints] or [0.0, 50.0]
    ys = [fp.y_mm for fp in board.footprints] or [0.0, 50.0]
    return (min(xs) - 5.0, min(ys) - 5.0, max(xs) + 5.0, max(ys) + 5.0)


def _move_footprint(fp: Any, new_x: float, new_y: float) -> None:
    dx = new_x - fp.x_mm
    dy = new_y - fp.y_mm
    fp.x_mm = round(new_x, 4)
    fp.y_mm = round(new_y, 4)
    for pad in fp.pads:
        pad.x_mm = round(pad.x_mm + dx, 4)
        pad.y_mm = round(pad.y_mm + dy, 4)


def _evaluate_board_placement(
    board: Any,
    constraints: PlacementConstraints,
) -> Tuple[float, float, int, int, float]:
    net_pts: Dict[int, List[Tuple[float, float]]] = {}
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net_code > 0:
                net_pts.setdefault(pad.net_code, []).append((pad.x_mm, pad.y_mm))
    hpwl = 0.0
    for pts in net_pts.values():
        if len(pts) >= 2:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            hpwl += (max(xs) - min(xs)) + (max(ys) - min(ys))

    overlaps = 0
    boxes = [_fp_bbox(fp) for fp in board.footprints]
    for i in range(len(boxes)):
        ax0, ay0, ax1, ay1 = boxes[i]
        for j in range(i + 1, len(boxes)):
            bx0, by0, bx1, by1 = boxes[j]
            if ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0:
                overlaps += 1

    xmin, ymin, xmax, ymax = _board_bounds_for_placement(board)
    m = constraints.edge_margin_mm
    b_viol = 0
    for fp in board.footprints:
        bx0, by0, bx1, by1 = _fp_bbox(fp)
        if bx0 < xmin + m or by0 < ymin + m or bx1 > xmax - m or by1 > ymax - m:
            b_viol += 1

    fp_by_ref = {fp.reference: fp for fp in board.footprints}
    max_decoup = 0.0
    decoup_penalty = 0.0
    for cap_ref, ic_ref in constraints.decoupling_pairs:
        if cap_ref in fp_by_ref and ic_ref in fp_by_ref:
            c, ic = fp_by_ref[cap_ref], fp_by_ref[ic_ref]
            d = math.hypot(c.x_mm - ic.x_mm, c.y_mm - ic.y_mm)
            max_decoup = max(max_decoup, d)
            if d > constraints.max_decoupling_dist_mm:
                decoup_penalty += (d - constraints.max_decoupling_dist_mm) * 10.0

    score = round(hpwl + overlaps * 100.0 + b_viol * 100.0 + decoup_penalty, 4)
    return score, round(hpwl, 4), overlaps, b_viol, round(max_decoup, 4)


def generate_placement_alternatives(
    board: Any,
    constraints: Optional[PlacementConstraints] = None,
    num_alternatives: int = 3,
) -> List[PlacementAlternative]:
    """Generate and score multiple valid placement alternatives without moving locked components."""
    import copy

    cfg = constraints or PlacementConstraints()
    strategies = ["connectivity_hpwl", "decoupling_priority", "compact_grid"]
    alternatives: List[PlacementAlternative] = []
    xmin, ymin, xmax, ymax = _board_bounds_for_placement(board)
    m = cfg.edge_margin_mm

    for idx in range(min(num_alternatives, len(strategies))):
        strat = strategies[idx]
        work = copy.deepcopy(board)
        fp_by_ref = {fp.reference: fp for fp in work.footprints}

        # Build net-to-footprint adjacency for connectivity-aware pull
        net_fps: Dict[int, List[Any]] = {}
        for fp in work.footprints:
            for pad in fp.pads:
                if pad.net_code > 0:
                    net_fps.setdefault(pad.net_code, []).append(fp)

        for fp in work.footprints:
            if fp.reference in cfg.locked_refs or getattr(fp, "locked", False):
                continue

            target_x, target_y = fp.x_mm, fp.y_mm
            if strat in ("connectivity_hpwl", "compact_grid"):
                neighbors: List[Tuple[float, float]] = []
                for pad in fp.pads:
                    for peer in net_fps.get(pad.net_code, []):
                        if peer.reference != fp.reference:
                            neighbors.append((peer.x_mm, peer.y_mm))
                if neighbors:
                    cx = sum(p[0] for p in neighbors) / len(neighbors)
                    cy = sum(p[1] for p in neighbors) / len(neighbors)
                    alpha = 0.45 if strat == "connectivity_hpwl" else 0.65
                    target_x = fp.x_mm + alpha * (cx - fp.x_mm)
                    target_y = fp.y_mm + alpha * (cy - fp.y_mm)

            if strat == "decoupling_priority":
                for cap_ref, ic_ref in cfg.decoupling_pairs:
                    if fp.reference == cap_ref and ic_ref in fp_by_ref:
                        ic = fp_by_ref[ic_ref]
                        dx, dy = ic.x_mm - fp.x_mm, ic.y_mm - fp.y_mm
                        dist = math.hypot(dx, dy)
                        if dist > 2.5:
                            target_x = ic.x_mm - (dx / dist) * 2.5
                            target_y = ic.y_mm - (dy / dist) * 2.5

            # Clamp to board boundary
            bx0, by0, bx1, by1 = _fp_bbox(fp)
            hw = (bx1 - bx0) / 2.0
            hh = (by1 - by0) / 2.0
            target_x = max(xmin + m + hw, min(xmax - m - hw, target_x))
            target_y = max(ymin + m + hh, min(ymax - m - hh, target_y))
            _move_footprint(fp, target_x, target_y)

        score, hpwl, overlaps, b_viol, max_decoup = _evaluate_board_placement(work, cfg)
        alternatives.append(
            PlacementAlternative(
                alternative_id=f"alt_{idx + 1}_{strat}",
                strategy=strat,
                positions={fp.reference: (fp.x_mm, fp.y_mm) for fp in work.footprints},
                score=score,
                hpwl_mm=hpwl,
                overlap_count=overlaps,
                boundary_violations=b_viol,
                decoupling_max_dist_mm=max_decoup,
            )
        )

    alternatives.sort(key=lambda a: a.score)
    return alternatives


def compare_placement_alternatives(alternatives: List[PlacementAlternative]) -> List[Dict[str, Any]]:
    """Return a ranked comparison table of placement alternatives."""
    ranked = sorted(alternatives, key=lambda a: a.score)
    return [
        {
            "rank": i + 1,
            "alternative_id": a.alternative_id,
            "strategy": a.strategy,
            "score": a.score,
            "hpwl_mm": a.hpwl_mm,
            "overlap_count": a.overlap_count,
            "boundary_violations": a.boundary_violations,
            "decoupling_max_dist_mm": a.decoupling_max_dist_mm,
        }
        for i, a in enumerate(ranked)
    ]


def apply_placement_alternative(
    board: Any,
    alternative: PlacementAlternative,
    constraints: Optional[PlacementConstraints] = None,
) -> Tuple[Any, Dict[str, Any]]:
    """Apply a user-approved placement alternative, preserving locked components and validating geometry."""
    import copy

    cfg = constraints or PlacementConstraints()
    work = copy.deepcopy(board)
    for fp in work.footprints:
        if fp.reference in cfg.locked_refs or getattr(fp, "locked", False):
            continue
        if fp.reference in alternative.positions:
            nx, ny = alternative.positions[fp.reference]
            _move_footprint(fp, nx, ny)

    score, hpwl, overlaps, b_viol, max_decoup = _evaluate_board_placement(work, cfg)
    return work, {
        "applied_id": alternative.alternative_id,
        "valid": overlaps == 0 and b_viol == 0,
        "score": score,
        "hpwl_mm": hpwl,
        "overlap_count": overlaps,
        "boundary_violations": b_viol,
        "decoupling_max_dist_mm": max_decoup,
    }

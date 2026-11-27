"""
KiCad Design Rule Checking (DRC) and Electrical Rules Engine.
Performs geometric clearance checks, short-circuit detection, and connectivity validation.
"""
from __future__ import annotations
import math
from typing import List, Dict, Any, Tuple
from shapely.geometry import LineString, Point as SPoint, Polygon
from backend.app.pcb.parser import KiCadPCB
from backend.app.pcb.models import DRCViolation, Point, TrackSegment, Via


def segment_distance(s1: TrackSegment, s2: TrackSegment) -> float:
    """Computes minimum distance between two line segments using Shapely."""
    l1 = LineString([(s1.start.x, s1.start.y), (s1.end.x, s1.end.y)])
    l2 = LineString([(s2.start.x, s2.start.y), (s2.end.x, s2.end.y)])
    return float(l1.distance(l2))


def point_to_segment_distance(pt: Point, s: TrackSegment) -> float:
    p = SPoint(pt.x, pt.y)
    l = LineString([(s.start.x, s.start.y), (s.end.x, s.end.y)])
    return float(p.distance(l))


def run_design_rule_check(
    board: KiCadPCB,
    min_clearance_mm: float = 0.2,
    min_track_width_mm: float = 0.15,
    min_edge_clearance_mm: float = 0.2
) -> List[DRCViolation]:
    """
    Executes comprehensive DRC checks on the KiCad PCB.
    Returns a list of DRCViolation instances.
    """
    violations: List[DRCViolation] = []
    v_idx = 1

    # 1. Unconnected Nets Check
    # For every net with >= 2 pads, check if all pads are connected via tracks & vias
    net_to_pads: Dict[int, List[Tuple[str, Point]]] = {}
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net_id > 0:
                net_to_pads.setdefault(pad.net_id, []).append((f"{fp.reference}.{pad.number}", pad.at))

    for nid, pads in net_to_pads.items():
        if len(pads) < 2:
            continue
        net_name = board.nets.get(nid).name if nid in board.nets else f"Net-{nid}"
        net_tracks = [t for t in board.tracks if t.net_id == nid]

        if not net_tracks:
            # Completely unrouted
            violations.append(DRCViolation(
                id=f"DRC-{v_idx:04d}",
                severity="ERROR",
                error_type="unconnected",
                description=f"Unconnected net '{net_name}': {len(pads)} pads have no routing traces",
                location=pads[0][1],
                net_id=nid,
                net_name=net_name,
                items=[p[0] for p in pads]
            ))
            v_idx += 1
            continue

        # Build connectivity graph between pads and track endpoints
        # Disjoint set / union-find on pad points
        pad_parents = list(range(len(pads)))

        def find(p: int) -> int:
            if pad_parents[p] != p:
                pad_parents[p] = find(pad_parents[p])
            return pad_parents[p]

        def union(p1: int, p2: int):
            r1, r2 = find(p1), find(p2)
            if r1 != r2:
                pad_parents[r2] = r1

        # Check which pads connect to which tracks (tolerance 0.05mm)
        tol = 0.08
        track_groups = []
        for trk in net_tracks:
            # Connect tracks that share endpoints
            connected_pads = [
                i for i, (_, pt) in enumerate(pads)
                if pt.distance_to(trk.start) <= tol or pt.distance_to(trk.end) <= tol
            ]
            for i in range(len(connected_pads) - 1):
                union(connected_pads[i], connected_pads[i+1])

        # Connect tracks with each other
        for i in range(len(net_tracks)):
            for j in range(i + 1, len(net_tracks)):
                t1, t2 = net_tracks[i], net_tracks[j]
                if (t1.start.distance_to(t2.start) <= tol or
                    t1.start.distance_to(t2.end) <= tol or
                    t1.end.distance_to(t2.start) <= tol or
                    t1.end.distance_to(t2.end) <= tol or
                    segment_distance(t1, t2) <= tol):
                    # Check if pads attach to either
                    p1_indices = [k for k, (_, pt) in enumerate(pads) if pt.distance_to(t1.start) <= tol or pt.distance_to(t1.end) <= tol]
                    p2_indices = [k for k, (_, pt) in enumerate(pads) if pt.distance_to(t2.start) <= tol or pt.distance_to(t2.end) <= tol]
                    for p1_i in p1_indices:
                        for p2_i in p2_indices:
                            union(p1_i, p2_i)

        distinct_roots = len(set(find(i) for i in range(len(pads))))
        if distinct_roots > 1:
            violations.append(DRCViolation(
                id=f"DRC-{v_idx:04d}",
                severity="ERROR",
                error_type="unconnected",
                description=f"Partially connected net '{net_name}': {distinct_roots} isolated pin clusters remain unconnected",
                location=pads[0][1],
                net_id=nid,
                net_name=net_name,
                items=[p[0] for p in pads]
            ))
            v_idx += 1

    # 2. Track Width Violations
    for trk in board.tracks:
        if trk.width < min_track_width_mm:
            violations.append(DRCViolation(
                id=f"DRC-{v_idx:04d}",
                severity="WARNING",
                error_type="track_width",
                description=f"Track width ({trk.width:.3f} mm) is smaller than minimum required ({min_track_width_mm:.3f} mm)",
                location=trk.start,
                net_id=trk.net_id,
                items=[f"Track on {trk.layer}"]
            ))
            v_idx += 1

    # 3. Clearance and Short Circuit Violations (same copper layer)
    num_tracks = len(board.tracks)
    for i in range(num_tracks):
        t1 = board.tracks[i]
        for j in range(i + 1, num_tracks):
            t2 = board.tracks[j]
            # Only check between DIFFERENT nets on the SAME layer
            if t1.net_id == t2.net_id or t1.layer != t2.layer:
                continue

            dist = segment_distance(t1, t2)
            copper_dist = dist - (t1.width / 2.0 + t2.width / 2.0)

            if copper_dist <= 0.001:
                # Direct short circuit!
                violations.append(DRCViolation(
                    id=f"DRC-{v_idx:04d}",
                    severity="ERROR",
                    error_type="short",
                    description=f"Short circuit between Net {t1.net_id} and Net {t2.net_id} on layer {t1.layer}",
                    location=t1.start,
                    net_id=t1.net_id,
                    items=[f"Track net {t1.net_id}", f"Track net {t2.net_id}"]
                ))
                v_idx += 1
            elif copper_dist < min_clearance_mm:
                # Clearance violation!
                violations.append(DRCViolation(
                    id=f"DRC-{v_idx:04d}",
                    severity="ERROR",
                    error_type="clearance",
                    description=f"Clearance violation: {copper_dist:.3f} mm between Net {t1.net_id} and Net {t2.net_id} (min {min_clearance_mm:.3f} mm)",
                    location=t1.start,
                    net_id=t1.net_id,
                    items=[f"Track net {t1.net_id}", f"Track net {t2.net_id}"]
                ))
                v_idx += 1

    # 4. Track to Pad Clearance (different nets, same layer)
    for trk in board.tracks:
        for fp in board.footprints:
            for pad in fp.pads:
                if pad.net_id == trk.net_id or pad.net_id == 0:
                    continue
                if trk.layer not in pad.layers:
                    continue

                d = point_to_segment_distance(pad.at, trk)
                pad_radius = max(pad.size.x, pad.size.y) / 2.0
                copper_dist = d - (trk.width / 2.0 + pad_radius)
                if copper_dist < min_clearance_mm:
                    violations.append(DRCViolation(
                        id=f"DRC-{v_idx:04d}",
                        severity="ERROR" if copper_dist <= 0 else "WARNING",
                        error_type="clearance",
                        description=f"Clearance violation: {copper_dist:.3f} mm between track (Net {trk.net_id}) and pad {fp.reference}.{pad.number} (Net {pad.net_id})",
                        location=pad.at,
                        net_id=trk.net_id,
                        items=[f"Track on {trk.layer}", f"Pad {fp.reference}.{pad.number}"]
                    ))
                    v_idx += 1

    # 5. Board Edge Clearance
    if board.outline.width > 0 and board.outline.height > 0:
        min_x = board.outline.min_x
        min_y = board.outline.min_y
        max_x = board.outline.max_x
        max_y = board.outline.max_y

        for trk in board.tracks:
            for pt in (trk.start, trk.end):
                dist_to_edge = min(
                    pt.x - min_x,
                    max_x - pt.x,
                    pt.y - min_y,
                    max_y - pt.y
                )
                if dist_to_edge < min_edge_clearance_mm:
                    violations.append(DRCViolation(
                        id=f"DRC-{v_idx:04d}",
                        severity="WARNING",
                        error_type="edge",
                        description=f"Copper feature too close to board edge ({dist_to_edge:.3f} mm < {min_edge_clearance_mm:.3f} mm)",
                        location=pt,
                        net_id=trk.net_id,
                        items=[f"Track point ({pt.x:.2f}, {pt.y:.2f})"]
                    ))
                    v_idx += 1

    return violations

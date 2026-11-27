"""Safe post-route geometry cleanup: collinear track merging and redundant via removal."""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Dict, List, Set, Tuple

try:
    from app.pcb.parser import PCBBoard, TrackSegment, Via
except ImportError:
    from backend.app.pcb.parser import PCBBoard, TrackSegment, Via


def _pt_key(x: float, y: float) -> Tuple[int, int]:
    return (round(x * 1000), round(y * 1000))


def _collinear(ax: float, ay: float, bx: float, by: float, cx: float, cy: float, tol: float = 1e-4) -> bool:
    """Return True if A, B, C are collinear and B lies between A and C."""
    cross = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    if abs(cross) > tol * max(1.0, math.hypot(cx - ax, cy - ay)):
        return False
    dot = (bx - ax) * (cx - bx) + (by - ay) * (cy - by)
    return dot >= -tol


def merge_collinear_tracks(
    tracks: List[TrackSegment],
    board: PCBBoard,
    vias: List[Via],
) -> List[TrackSegment]:
    """Merge consecutive collinear segments sharing a degree-2 vertex with no pad or via."""
    if len(tracks) < 2:
        return list(tracks)

    # Protected vertices: pads and vias cannot be merged through
    protected: Set[Tuple[int, int]] = set()
    for fp in board.footprints:
        for p in fp.pads:
            protected.add(_pt_key(p.x_mm, p.y_mm))
    for v in board.vias:
        protected.add(_pt_key(v.x_mm, v.y_mm))
    for v in vias:
        protected.add(_pt_key(v.x_mm, v.y_mm))

    # Group by (net_code, layer, round(width_mm, 4))
    groups: Dict[Tuple[int, str, float], List[TrackSegment]] = defaultdict(list)
    for t in tracks:
        groups[(t.net_code, t.layer, round(t.width_mm, 4))].append(t)

    merged_all: List[TrackSegment] = []
    for (net_code, layer, width_mm), segs in groups.items():
        # Iteratively merge degree-2 collinear vertices
        cur = list(segs)
        changed = True
        while changed:
            changed = False
            adj: Dict[Tuple[int, int], List[int]] = defaultdict(list)
            for idx, s in enumerate(cur):
                adj[_pt_key(s.x1_mm, s.y1_mm)].append(idx)
                adj[_pt_key(s.x2_mm, s.y2_mm)].append(idx)

            for v_key, idxs in adj.items():
                if len(idxs) != 2 or v_key in protected:
                    continue
                i1, i2 = idxs[0], idxs[1]
                if i1 == i2:
                    continue
                s1, s2 = cur[i1], cur[i2]
                # Find shared vertex and outer endpoints
                p1a, p1b = _pt_key(s1.x1_mm, s1.y1_mm), _pt_key(s1.x2_mm, s1.y2_mm)
                p2a, p2b = _pt_key(s2.x1_mm, s2.y1_mm), _pt_key(s2.x2_mm, s2.y2_mm)
                ax, ay = (s1.x2_mm, s1.y2_mm) if p1a == v_key else (s1.x1_mm, s1.y1_mm)
                bx, by = (s1.x1_mm, s1.y1_mm) if p1a == v_key else (s1.x2_mm, s1.y2_mm)
                cx, cy = (s2.x2_mm, s2.y2_mm) if p2a == v_key else (s2.x1_mm, s2.y1_mm)

                if _collinear(ax, ay, bx, by, cx, cy):
                    new_seg = TrackSegment(
                        x1_mm=ax, y1_mm=ay, x2_mm=cx, y2_mm=cy,
                        width_mm=s1.width_mm, layer=layer, net_code=net_code,
                    )
                    hi, lo = max(i1, i2), min(i1, i2)
                    cur.pop(hi)
                    cur.pop(lo)
                    cur.append(new_seg)
                    changed = True
                    break
        merged_all.extend(cur)

    return merged_all


def remove_redundant_vias(
    vias: List[Via],
    tracks: List[TrackSegment],
    board: PCBBoard,
) -> List[Via]:
    """Remove a via only if all connected tracks/pads at its location are on a single layer."""
    if not vias:
        return []

    kept: List[Via] = []
    for v in vias:
        vk = _pt_key(v.x_mm, v.y_mm)
        layers_at_pt: Set[str] = set()
        for t in tracks:
            if t.net_code == v.net_code and (_pt_key(t.x1_mm, t.y1_mm) == vk or _pt_key(t.x2_mm, t.y2_mm) == vk):
                layers_at_pt.add(t.layer)
        for fp in board.footprints:
            for p in fp.pads:
                if p.net_code == v.net_code and _pt_key(p.x_mm, p.y_mm) == vk:
                    layers_at_pt.update(l for l in p.layers if l.endswith(".Cu"))
        # Keep via if it bridges >= 2 layers (or if *.Cu pad is present)
        if len(layers_at_pt) >= 2 or "*.Cu" in layers_at_pt:
            kept.append(v)
    return kept

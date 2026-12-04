"""
Deterministic PCB Connectivity & Net-Graph Analysis Engine.

Computes electrical connectivity per net from parsed KiCad PCB geometry
(pads, tracks, vias) using exact 2D geometric intersection/overlap
and Union-Find connected-component analysis.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Set, Tuple

from shapely.affinity import rotate as shapely_rotate
from shapely.geometry import LineString, Point as ShapelyPoint, Polygon, box
from shapely.validation import make_valid
from .layer_span import via_copper_layers

try:
    from app.pcb.parser import CopperZone, PCBBoard, Pad, TrackSegment, Via, ZonePolygon
except ImportError:
    from backend.app.pcb.parser import CopperZone, PCBBoard, Pad, TrackSegment, Via, ZonePolygon

GEOM_TOL_MM = 1e-3  # 1 micrometer geometric tolerance
PadKey = Tuple[str, str, float, float, Tuple[str, ...], int]
ConnectionKey = Tuple[int, PadKey, PadKey]


def _pad_key(reference: str, pad: Pad) -> PadKey:
    return reference, pad.pad_id, pad.x_mm, pad.y_mm, tuple(sorted(pad.layers)), pad.net_code


def _candidate_sort_key(candidate: Dict[str, Any]) -> Tuple[Any, ...]:
    """Return a stable ordering key for reported unrouted connections."""
    return (
        int(candidate.get("net_id", 0)),
        float(candidate.get("distance_mm", 0.0)),
        str(candidate.get("from_ref", "")),
        str(candidate.get("from_pad", "")),
        str(candidate.get("to_ref", "")),
        str(candidate.get("to_pad", "")),
    )


def _expand_layers(layers: List[str], board_copper_layers: List[str]) -> Set[str]:
    """Expand wildcard copper layers (e.g. '*.Cu') into concrete board copper layers."""
    expanded: Set[str] = set()
    board_set = set(board_copper_layers)
    for lyr in layers:
        if lyr == "*.Cu":
            expanded.update(board_copper_layers)
        elif lyr in board_set or lyr.endswith(".Cu"):
            expanded.add(lyr)
    return expanded


def _point_to_segment_dist(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> float:
    """Minimum Euclidean distance from point (px, py) to segment (x1, y1)-(x2, y2)."""
    dx = x2 - x1
    dy = y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _segments_intersect(
    ax1: float, ay1: float, ax2: float, ay2: float,
    bx1: float, by1: float, bx2: float, by2: float,
) -> bool:
    """Check if two 2D line segments intersect."""
    def ccw(px1: float, py1: float, px2: float, py2: float, px3: float, py3: float) -> float:
        return (px2 - px1) * (py3 - py1) - (py2 - py1) * (px3 - px1)

    d1 = ccw(bx1, by1, bx2, by2, ax1, ay1)
    d2 = ccw(bx1, by1, bx2, by2, ax2, ay2)
    d3 = ccw(ax1, ay1, ax2, ay2, bx1, by1)
    d4 = ccw(ax1, ay1, ax2, ay2, bx2, by2)

    return ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and (
        (d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)
    )


def _segment_to_segment_dist(
    ax1: float, ay1: float, ax2: float, ay2: float,
    bx1: float, by1: float, bx2: float, by2: float,
) -> float:
    """Minimum Euclidean distance between two 2D line segments."""
    if _segments_intersect(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2):
        return 0.0
    return min(
        _point_to_segment_dist(ax1, ay1, bx1, by1, bx2, by2),
        _point_to_segment_dist(ax2, ay2, bx1, by1, bx2, by2),
        _point_to_segment_dist(bx1, by1, ax1, ay1, ax2, ay2),
        _point_to_segment_dist(bx2, by2, ax1, ay1, ax2, ay2),
    )


def _point_touches_pad(
    px: float, py: float, pad: Pad, extra_radius: float, rot_deg: float = 0.0
) -> bool:
    """Check if a point with given clearance/radius touches a (possibly rotated) pad."""
    dx = px - pad.x_mm
    dy = py - pad.y_mm
    if abs(rot_deg) > 1e-6:
        rad = math.radians(-rot_deg)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        lx = dx * cos_a - dy * sin_a
        ly = dx * sin_a + dy * cos_a
    else:
        lx, ly = dx, dy

    hw = (pad.width_mm / 2.0) + extra_radius
    hh = (pad.height_mm / 2.0) + extra_radius
    if pad.shape in ("circle", "round"):
        r = max(pad.width_mm, pad.height_mm) / 2.0 + extra_radius
        return (lx * lx + ly * ly) <= (r * r)
    return abs(lx) <= hw and abs(ly) <= hh


def _segment_touches_pad(track: TrackSegment, pad: Pad, rot_deg: float = 0.0) -> bool:
    """Check if a copper track segment electrically touches a pad."""
    extra = (track.width_mm / 2.0) + GEOM_TOL_MM
    if _point_touches_pad(track.x1_mm, track.y1_mm, pad, extra, rot_deg):
        return True
    if _point_touches_pad(track.x2_mm, track.y2_mm, pad, extra, rot_deg):
        return True
    dx = track.x2_mm - track.x1_mm
    dy = track.y2_mm - track.y1_mm
    l2 = dx * dx + dy * dy
    if l2 > 1e-12:
        t = max(
            0.0,
            min(1.0, ((pad.x_mm - track.x1_mm) * dx + (pad.y_mm - track.y1_mm) * dy) / l2),
        )
        cx = track.x1_mm + t * dx
        cy = track.y1_mm + t * dy
        if _point_touches_pad(cx, cy, pad, extra, rot_deg):
            return True
    return False


def _pad_to_shapely(pad: Pad, rot_deg: float = 0.0, tol: float = GEOM_TOL_MM) -> Any:
    """Convert a Pad into a Shapely 2D geometry with tolerance."""
    if pad.custom_copper_geometry is not None:
        return pad.custom_copper_geometry.buffer(tol) if tol else pad.custom_copper_geometry
    if pad.shape in ("circle", "round"):
        r = max(pad.width_mm, pad.height_mm) / 2.0 + tol
        return ShapelyPoint(pad.x_mm, pad.y_mm).buffer(r)
    hw = pad.width_mm / 2.0 + tol
    hh = pad.height_mm / 2.0 + tol
    geom = box(pad.x_mm - hw, pad.y_mm - hh, pad.x_mm + hw, pad.y_mm + hh)
    if abs(rot_deg) > 1e-6:
        geom = shapely_rotate(geom, rot_deg, origin=(pad.x_mm, pad.y_mm))
    return geom


def _zone_poly_to_shapely(zp: ZonePolygon) -> Optional[Any]:
    """Convert a ZonePolygon (with optional holes) into a valid Shapely geometry."""
    if len(zp.points) < 3:
        return None
    poly = Polygon(zp.points, holes=zp.holes if zp.holes else None)
    if not poly.is_valid:
        poly = make_valid(poly)
    if poly.is_empty:
        return None
    return poly


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _analyze_single_net(
    board: PCBBoard,
    net_id: int,
    copper_layers: List[str],
    net_pads: List[Tuple[str, Pad, float]],
    net_tracks: List[TrackSegment],
    net_vias: List[Via],
    net_zones: List[CopperZone],
    excluded_pairs: Optional[Set[ConnectionKey]] = None,
    include_pad_keys: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], int, int, int]:
    """Compute connectivity, missing candidates, and zone stats for a single net."""
    net_name = (
        board.nets[net_id].name
        if net_id in board.nets
        else f"NET_{net_id}"
    )
    if net_pads and net_pads[0][1].net_name:
        net_name = net_pads[0][1].net_name

    # Build Shapely geometries for filled zone polygons on this net
    zone_items: List[Tuple[CopperZone, ZonePolygon, Any]] = []
    for z in net_zones:
        for zp in z.filled_polygons:
            geom = _zone_poly_to_shapely(zp)
            if geom is not None:
                zone_items.append((z, zp, geom))

    n_p = len(net_pads)
    n_t = len(net_tracks)
    n_v = len(net_vias)
    n_z = len(zone_items)
    uf = _UnionFind(n_p + n_t + n_v + n_z)

    pad_layers = [_expand_layers(p.layers, copper_layers) for _, p, _ in net_pads]
    via_layers = [via_copper_layers(v.layers, copper_layers) for v in net_vias]

    # Precompute AABBs for tracks and pads to skip non-overlapping pairs in O(1)
    pad_aabb = [
        (
            p.x_mm - max(p.width_mm, p.height_mm) / 2.0 - GEOM_TOL_MM,
            p.y_mm - max(p.width_mm, p.height_mm) / 2.0 - GEOM_TOL_MM,
            p.x_mm + max(p.width_mm, p.height_mm) / 2.0 + GEOM_TOL_MM,
            p.y_mm + max(p.width_mm, p.height_mm) / 2.0 + GEOM_TOL_MM,
        )
        for _, p, _ in net_pads
    ]
    track_aabb = [
        (
            min(tr.x1_mm, tr.x2_mm) - tr.width_mm / 2.0 - GEOM_TOL_MM,
            min(tr.y1_mm, tr.y2_mm) - tr.width_mm / 2.0 - GEOM_TOL_MM,
            max(tr.x1_mm, tr.x2_mm) + tr.width_mm / 2.0 + GEOM_TOL_MM,
            max(tr.y1_mm, tr.y2_mm) + tr.width_mm / 2.0 + GEOM_TOL_MM,
        )
        for tr in net_tracks
    ]

    # 1. Pad <-> Track
    for pi, (_, pad, rot_deg) in enumerate(net_pads):
        px0, py0, px1, py1 = pad_aabb[pi]
        p_layers = pad_layers[pi]
        for ti, tr in enumerate(net_tracks):
            if tr.layer not in p_layers:
                continue
            tx0, ty0, tx1, ty1 = track_aabb[ti]
            if tx1 < px0 or tx0 > px1 or ty1 < py0 or ty0 > py1:
                continue
            if _segment_touches_pad(tr, pad, rot_deg):
                uf.union(pi, n_p + ti)

    # 2. Track <-> Track (same layer)
    for i in range(n_t):
        t1 = net_tracks[i]
        ax0, ay0, ax1, ay1 = track_aabb[i]
        for j in range(i + 1, n_t):
            t2 = net_tracks[j]
            if t1.layer != t2.layer:
                continue
            bx0, by0, bx1, by1 = track_aabb[j]
            if bx1 < ax0 or bx0 > ax1 or by1 < ay0 or by0 > ay1:
                continue
            dist = _segment_to_segment_dist(
                t1.x1_mm, t1.y1_mm, t1.x2_mm, t1.y2_mm,
                t2.x1_mm, t2.y1_mm, t2.x2_mm, t2.y2_mm,
            )
            if dist <= (t1.width_mm + t2.width_mm) / 2.0 + GEOM_TOL_MM:
                uf.union(n_p + i, n_p + j)

    # 3. Via <-> Track (within via layer span)
    for vi, via in enumerate(net_vias):
        vr = via.size_mm / 2.0 + GEOM_TOL_MM
        vx0, vy0, vx1, vy1 = via.x_mm - vr, via.y_mm - vr, via.x_mm + vr, via.y_mm + vr
        v_layers = via_layers[vi]
        for ti, tr in enumerate(net_tracks):
            if tr.layer not in v_layers:
                continue
            tx0, ty0, tx1, ty1 = track_aabb[ti]
            if tx1 < vx0 or tx0 > vx1 or ty1 < vy0 or ty0 > vy1:
                continue
            dist = _point_to_segment_dist(
                via.x_mm, via.y_mm, tr.x1_mm, tr.y1_mm, tr.x2_mm, tr.y2_mm
            )
            if dist <= (via.size_mm / 2.0) + (tr.width_mm / 2.0) + GEOM_TOL_MM:
                uf.union(n_p + n_t + vi, n_p + ti)

    # 4. Via <-> Pad (shared copper layer)
    for vi, via in enumerate(net_vias):
        for pi, (_, pad, rot_deg) in enumerate(net_pads):
            if via_layers[vi] & pad_layers[pi]:
                if _point_touches_pad(
                    via.x_mm, via.y_mm, pad, (via.size_mm / 2.0) + GEOM_TOL_MM, rot_deg
                ):
                    uf.union(n_p + n_t + vi, pi)

    # 5. Zone <-> Pad, Track, Via, and Zone <-> Zone
    pads_through_zones = 0
    tracks_through_zones = 0
    zone_components = 0
    if n_z > 0:
        pad_geoms = [_pad_to_shapely(pad, rot_deg) for _, pad, rot_deg in net_pads]
        track_geoms = [
            LineString([(tr.x1_mm, tr.y1_mm), (tr.x2_mm, tr.y2_mm)]).buffer(
                tr.width_mm / 2.0 + GEOM_TOL_MM
            )
            for tr in net_tracks
        ]
        via_geoms = [
            ShapelyPoint(via.x_mm, via.y_mm).buffer(via.size_mm / 2.0 + GEOM_TOL_MM)
            for via in net_vias
        ]

        pad_touched_zone: Set[int] = set()
        track_touched_zone: Set[int] = set()

        for zi, (z, zp, z_geom) in enumerate(zone_items):
            z_node = n_p + n_t + n_v + zi

            # Pad <-> Zone
            if z.pad_connection != "none":
                for pi, (_, pad, _) in enumerate(net_pads):
                    if z.pad_connection == "thru_hole_only" and pad.pad_type != "thru_hole":
                        continue
                    if zp.layer in pad_layers[pi] and pad_geoms[pi].intersects(z_geom):
                        uf.union(pi, z_node)
                        pad_touched_zone.add(pi)

            # Track <-> Zone
            for ti, tr in enumerate(net_tracks):
                if tr.layer == zp.layer and track_geoms[ti].intersects(z_geom):
                    uf.union(n_p + ti, z_node)
                    track_touched_zone.add(ti)

            # Via <-> Zone
            for vi, via in enumerate(net_vias):
                if zp.layer in via_layers[vi] and via_geoms[vi].intersects(z_geom):
                    uf.union(n_p + n_t + vi, z_node)

        # Zone <-> Zone (same layer overlapping)
        for zi in range(n_z):
            for zj in range(zi + 1, n_z):
                if zone_items[zi][1].layer == zone_items[zj][1].layer:
                    if zone_items[zi][2].intersects(zone_items[zj][2]):
                        uf.union(n_p + n_t + n_v + zi, n_p + n_t + n_v + zj)

        pads_through_zones = len(pad_touched_zone)
        tracks_through_zones = len(track_touched_zone)
        zone_roots = {uf.find(n_p + n_t + n_v + zi) for zi in range(n_z)}
        zone_components = len(zone_roots)

    # Group pads by connected component
    comp_map: Dict[int, List[Tuple[str, Pad]]] = {}
    for pi, (ref, pad, _) in enumerate(net_pads):
        root = uf.find(pi)
        comp_map.setdefault(root, []).append((ref, pad))

    components = list(comp_map.values())
    comp_count = len(components)
    is_complete = True if n_p <= 1 else (comp_count == 1)

    net_missing: List[Dict[str, Any]] = []
    if not is_complete:
        remaining_idx = set(range(1, comp_count))
        best_edges: Dict[int, Tuple[float, int, str, Pad, str, Pad]] = {}
        source_idx = 0
        while remaining_idx:
            # Prim's frontier only needs distances from the newly added component.
            for target_idx in remaining_idx:
                best = best_edges.get(target_idx)
                for r1, p1 in components[source_idx]:
                    for r2, p2 in components[target_idx]:
                        if excluded_pairs:
                            first, second = _pad_key(r1, p1), _pad_key(r2, p2)
                            if (net_id, first, second) in excluded_pairs or (net_id, second, first) in excluded_pairs:
                                continue
                        distance = math.hypot(p1.x_mm - p2.x_mm, p1.y_mm - p2.y_mm)
                        if best is None or (distance, source_idx) < best[:2]:
                            best = (distance, source_idx, r1, p1, r2, p2)
                if best is not None:
                    best_edges[target_idx] = best
            if not best_edges:
                source_idx = min(remaining_idx)
                remaining_idx.remove(source_idx)
                continue
            source_idx = min(best_edges, key=lambda target_idx: (*best_edges[target_idx][:2], target_idx))
            remaining_idx.remove(source_idx)
            d, _, r1, p1, r2, p2 = best_edges.pop(source_idx)
            net_missing.append(
                {
                    "net_id": net_id,
                    "net_name": net_name,
                    "from_ref": r1,
                    "from_pad": p1.pad_id,
                    "to_ref": r2,
                    "to_pad": p2.pad_id,
                    "from_pos": {"x": p1.x_mm, "y": p1.y_mm},
                    "to_pos": {"x": p2.x_mm, "y": p2.y_mm},
                    "distance_mm": round(d, 3),
                }
            )
            if include_pad_keys:
                net_missing[-1]["_from_pad_key"] = _pad_key(r1, p1)
                net_missing[-1]["_to_pad_key"] = _pad_key(r2, p2)

    net_result = {
        "net_id": net_id,
        "net_name": net_name,
        "pad_count": n_p,
        "track_count": n_t,
        "via_count": n_v,
        "connected_components": comp_count,
        "is_complete": is_complete,
    }
    return net_result, net_missing, pads_through_zones, tracks_through_zones, zone_components


def refresh_net_connectivity(
    board: PCBBoard, prev_conn: Dict[str, Any], net_id: int,
    *, excluded_pairs: Optional[Set[ConnectionKey]] = None, include_pad_keys: bool = False,
) -> Dict[str, Any]:
    """Incrementally recompute connectivity only for `net_id` and update `prev_conn`."""
    copper_layers = board.copper_layers or ["F.Cu", "B.Cu"]

    net_pads: List[Tuple[str, Pad, float]] = []
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net_code == net_id:
                net_pads.append((fp.reference, pad, fp.rotation_deg))

    net_tracks = [tr for tr in board.tracks if tr.net_code == net_id]
    net_vias = [via for via in board.vias if via.net_code == net_id]
    net_zones = [
        z for z in getattr(board, "zones", [])
        if not z.is_keepout and z.net_code == net_id
    ]

    net_result, net_missing, _, _, _ = _analyze_single_net(
        board, net_id, copper_layers, net_pads, net_tracks, net_vias, net_zones,
        excluded_pairs=excluded_pairs, include_pad_keys=include_pad_keys,
    )

    nets = prev_conn.get("nets", [])
    replaced = False
    for idx, entry in enumerate(nets):
        if entry.get("net_id") == net_id:
            nets[idx] = net_result
            replaced = True
            break
    if not replaced:
        nets.append(net_result)
        nets.sort(key=lambda e: e["net_id"])

    prev_cands = prev_conn.get("missing_connection_candidates", [])
    updated_cands = [c for c in prev_cands if c.get("net_id") != net_id]
    if net_missing:
        updated_cands.extend(net_missing)
        updated_cands.sort(key=_candidate_sort_key)
    prev_conn["missing_connection_candidates"] = updated_cands

    prev_conn["fully_connected_nets"] = sum(1 for n in nets if n.get("is_complete"))
    prev_conn["incomplete_nets"] = sum(1 for n in nets if not n.get("is_complete"))
    prev_conn["total_nets"] = len(nets)
    return prev_conn


def analyze_board_connectivity(board: PCBBoard, *, include_pad_keys: bool = False) -> Dict[str, Any]:
    """Perform deterministic copper connectivity analysis on a parsed KiCad PCBBoard."""
    copper_layers = board.copper_layers or ["F.Cu", "B.Cu"]

    pads_by_net: Dict[int, List[Tuple[str, Pad, float]]] = {}
    total_pads = 0
    for fp in board.footprints:
        for pad in fp.pads:
            total_pads += 1
            if pad.net_code > 0:
                pads_by_net.setdefault(pad.net_code, []).append(
                    (fp.reference, pad, fp.rotation_deg)
                )

    tracks_by_net: Dict[int, List[TrackSegment]] = {}
    for tr in board.tracks:
        if tr.net_code > 0:
            tracks_by_net.setdefault(tr.net_code, []).append(tr)

    vias_by_net: Dict[int, List[Via]] = {}
    for via in board.vias:
        if via.net_code > 0:
            vias_by_net.setdefault(via.net_code, []).append(via)

    zones_by_net: Dict[int, List[CopperZone]] = {}
    zones_per_layer: Dict[str, int] = {}
    zones_per_net: Dict[str, int] = {}
    total_zones = 0
    keepout_zones = 0
    filled_polygon_count = 0
    unfilled_copper_zones = 0

    for z in getattr(board, "zones", []):
        if z.is_keepout:
            keepout_zones += 1
            continue
        total_zones += 1
        for lyr in z.layers:
            zones_per_layer[lyr] = zones_per_layer.get(lyr, 0) + 1
        z_net_label = z.net_name or (board.nets[z.net_code].name if z.net_code in board.nets else f"NET_{z.net_code}")
        zones_per_net[z_net_label] = zones_per_net.get(z_net_label, 0) + 1
        filled_polygon_count += len(z.filled_polygons)
        if not z.filled_polygons:
            unfilled_copper_zones += 1
        if z.net_code > 0:
            zones_by_net.setdefault(z.net_code, []).append(z)

    all_net_ids = sorted(
        set(pads_by_net.keys())
        | set(tracks_by_net.keys())
        | set(vias_by_net.keys())
        | set(zones_by_net.keys())
    )

    fully_connected_nets = 0
    incomplete_nets = 0
    net_results: List[Dict[str, Any]] = []
    missing_candidates: List[Dict[str, Any]] = []
    pads_connected_through_zones = 0
    tracks_connected_through_zones = 0
    connected_zone_components = 0

    for net_id in all_net_ids:
        net_result, net_missing, pz, tz, zc = _analyze_single_net(
            board,
            net_id,
            copper_layers,
            pads_by_net.get(net_id, []),
            tracks_by_net.get(net_id, []),
            vias_by_net.get(net_id, []),
            zones_by_net.get(net_id, []),
            include_pad_keys=include_pad_keys,
        )
        pads_connected_through_zones += pz
        tracks_connected_through_zones += tz
        connected_zone_components += zc
        if net_result["is_complete"]:
            fully_connected_nets += 1
        else:
            incomplete_nets += 1
            missing_candidates.extend(net_missing)
        net_results.append(net_result)

    missing_candidates.sort(key=_candidate_sort_key)

    warnings: List[str] = []
    unsupported_geometry: List[str] = []
    if unfilled_copper_zones > 0:
        unsupported_geometry.append("unfilled_copper_zones")
        warnings.append(
            f"{unfilled_copper_zones} copper zone(s) have no filled_polygon geometry; "
            "zone outlines are not treated as copper."
        )

    return {
        "total_nets": len(all_net_ids),
        "fully_connected_nets": fully_connected_nets,
        "incomplete_nets": incomplete_nets,
        "total_pads": total_pads,
        "total_zones": total_zones,
        "keepout_zones": keepout_zones,
        "zones_per_layer": zones_per_layer,
        "zones_per_net": zones_per_net,
        "filled_polygon_count": filled_polygon_count,
        "connected_zone_components": connected_zone_components,
        "pads_connected_through_zones": pads_connected_through_zones,
        "tracks_connected_through_zones": tracks_connected_through_zones,
        "nets": net_results,
        "missing_connection_candidates": missing_candidates,
        "warnings": warnings,
        "unsupported_geometry": unsupported_geometry,
    }

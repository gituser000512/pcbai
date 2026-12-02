"""Independent route geometry and clearance validation using Shapely."""
from __future__ import annotations

from typing import List, Optional, Set, Tuple
import math

from shapely.affinity import rotate as shapely_rotate
from shapely.geometry import LineString, Point, Polygon, box

try:
    from app.pcb.parser import PCBBoard, Pad, TrackSegment, Via
except ImportError:
    from backend.app.pcb.parser import PCBBoard, Pad, TrackSegment, Via


def _pad_polygon(pad: Pad) -> Polygon:
    """Build exact Shapely copper polygon for a pad (respecting shape and rotation)."""
    w = max(pad.width_mm, 1e-4)
    h = max(pad.height_mm, 1e-4)
    shape = (pad.shape or "rect").lower()
    if pad.custom_copper_geometry is not None:
        return pad.custom_copper_geometry
    if shape == "circle" or (shape == "oval" and abs(w - h) < 1e-4):
        return Point(pad.x_mm, pad.y_mm).buffer(max(w, h) / 2.0, quad_segs=16)

    poly = box(pad.x_mm - w / 2.0, pad.y_mm - h / 2.0, pad.x_mm + w / 2.0, pad.y_mm + h / 2.0)
    rot = getattr(pad, "angle_deg", getattr(pad, "rotation_deg", 0.0))
    if rot:
        poly = shapely_rotate(poly, -rot, origin=(pad.x_mm, pad.y_mm))
    return poly


def _track_polygon(tr: TrackSegment) -> Polygon:
    """Build Shapely copper polygon for a track segment."""
    r = max(tr.width_mm, 1e-4) / 2.0
    if abs(tr.x1_mm - tr.x2_mm) < 1e-6 and abs(tr.y1_mm - tr.y2_mm) < 1e-6:
        return Point(tr.x1_mm, tr.y1_mm).buffer(r, quad_segs=12)
    return LineString([(tr.x1_mm, tr.y1_mm), (tr.x2_mm, tr.y2_mm)]).buffer(r, cap_style=1, quad_segs=12)


def _via_polygon(via: Via) -> Polygon:
    """Build Shapely copper polygon for a via."""
    return Point(via.x_mm, via.y_mm).buffer(max(via.size_mm, 1e-4) / 2.0, quad_segs=16)


def _via_layers(via: Via, board_layers: List[str]) -> Set[str]:
    """Return the set of copper layers occupied by a via.

    Standard through-vias in KiCad always span all copper layers (F.Cu through B.Cu),
    even if the router tagged only the two transition layers.
    """
    return set(board_layers) if board_layers else {"F.Cu", "B.Cu"}


def _pad_on_layer(pad: Pad, layer: str) -> bool:
    return "*.Cu" in pad.layers or layer in pad.layers


def _check_clearance(
    geom_a: Polygon,
    geom_b: Polygon,
    clearance_mm: float,
    tol: float,
    label: str,
) -> Optional[str]:
    """Return error string if geom_a and geom_b intersect or violate clearance."""
    dist = geom_a.distance(geom_b)
    if dist < tol:
        return f"Short circuit against {label}"
    # Export rounds endpoints to four decimal places. Keep a small margin
    # through that round trip instead of accepting a clearance shortfall.
    if clearance_mm > 0 and dist < clearance_mm + 0.0001:
        return f"Clearance violation ({dist:.3f}mm < {clearance_mm:.3f}mm) against {label}"
    return None


def _arc_points(start: dict, mid: dict, end: dict, num_segments: int = 16) -> List[Tuple[float, float]]:
    """Sample a 3-point KiCad arc (start, mid, end) into polyline points."""
    x1, y1 = start["x"], start["y"]
    x2, y2 = mid["x"], mid["y"]
    x3, y3 = end["x"], end["y"]
    d = 2.0 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-9:
        return [(x1, y1), (x2, y2), (x3, y3)]
    ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / d
    uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1 = math.atan2(y1 - uy, x1 - ux)
    a2 = math.atan2(y2 - uy, x2 - ux)
    a3 = math.atan2(y3 - uy, x3 - ux)

    def _norm(a: float) -> float:
        return a % (2.0 * math.pi)

    da_mid = (_norm(a2 - a1))
    da_end = (_norm(a3 - a1))
    if da_mid <= da_end:
        sweep = da_end
    else:
        sweep = da_end - 2.0 * math.pi
    return [(ux + r * math.cos(a1 + sweep * i / num_segments), uy + r * math.sin(a1 + sweep * i / num_segments)) for i in range(num_segments + 1)]


def edge_cut_geometries(board: PCBBoard) -> List[LineString]:
    """Build Shapely LineString geometries for all Edge.Cuts shapes (board and footprint-local)."""
    geoms: List[LineString] = []
    shapes = getattr(board.boundary, "shapes", None) or []
    for s in shapes:
        stype = s.get("type", "")
        if stype in ("gr_line", "fp_line") and "start" in s and "end" in s:
            geoms.append(LineString([(s["start"]["x"], s["start"]["y"]), (s["end"]["x"], s["end"]["y"])]))
        elif stype in ("gr_arc", "fp_arc") and "start" in s and "mid" in s and "end" in s:
            geoms.append(LineString(_arc_points(s["start"], s["mid"], s["end"])))
        elif stype in ("gr_rect", "fp_rect") and "start" in s and "end" in s:
            x1, y1 = s["start"]["x"], s["start"]["y"]
            x2, y2 = s["end"]["x"], s["end"]["y"]
            geoms.append(LineString([(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]))
        elif stype in ("gr_circle", "fp_circle") and "center" in s and "end" in s:
            r = math.hypot(s["end"]["x"] - s["center"]["x"], s["end"]["y"] - s["center"]["y"])
            if r > 1e-4:
                geoms.append(Point(s["center"]["x"], s["center"]["y"]).buffer(r, quad_segs=16).exterior)
        elif "pts" in s and len(s["pts"]) >= 2:
            pts = [(p["x"], p["y"]) for p in s["pts"]]
            geoms.append(LineString(pts))
    return geoms


def validate_route(
    board: PCBBoard,
    new_tracks: List[TrackSegment],
    new_vias: List[Via],
    net_code: int,
    clearance_mm: float = 0.2,
    edge_clearance_mm: float = 0.30,
) -> Tuple[bool, str]:
    """Validate that new tracks/vias do not cause shorts, clearance, keepout, or boundary violations."""
    # Strictly tighter than DRCEngine clearance threshold (1e-4) so approved routes pass full-board DRC
    tol = 5e-5
    hole_to_hole_mm = 0.25
    hole_clearance_mm = 0.25
    board_layers = board.copper_layers or ["F.Cu", "B.Cu"]

    boundary_poly: Optional[Polygon] = None
    if board.boundary and board.boundary.width > 0 and board.boundary.height > 0:
        bb = board.boundary
        boundary_poly = box(bb.min_x, bb.min_y, bb.max_x, bb.max_y)
    edge_geoms = edge_cut_geometries(board)
    pad_obstacles = []
    for footprint in board.footprints:
        for pad in footprint.pads:
            custom = pad.custom_copper_geometry
            radius = max(math.hypot(pad.width_mm, pad.height_mm), pad.drill_mm) / 2.0
            bounds = (pad.x_mm - radius, pad.y_mm - radius, pad.x_mm + radius, pad.y_mm + radius)
            if custom is not None:
                bounds = custom.bounds
            pad_obstacles.append((footprint.reference, pad, bounds, custom))

    # A routing transaction may contain several segments/vias which are not
    # present in board.tracks/board.vias yet.  Validate those candidates
    # against one another before checking the existing board, otherwise a
    # transaction can introduce a cross-net short that incremental checks miss.
    for i, first in enumerate(new_tracks):
        first_poly = _track_polygon(first)
        for second in new_tracks[i + 1 :]:
            if first.layer != second.layer or first.net_code == second.net_code:
                continue
            err = _check_clearance(first_poly, _track_polygon(second), clearance_mm, tol,
                                   f"new track on net {second.net_code}")
            if err:
                return False, err

    for i, first in enumerate(new_vias):
        first_poly = _via_polygon(first)
        for second in new_vias[i + 1 :]:
            center_dist = math.hypot(first.x_mm - second.x_mm, first.y_mm - second.y_mm)
            hole_dist = center_dist - (first.drill_mm / 2.0 + second.drill_mm / 2.0)
            if hole_dist < hole_to_hole_mm - tol:
                return False, f"Hole-to-hole clearance violation ({hole_dist:.3f}mm < {hole_to_hole_mm:.3f}mm) between new vias"
            if first.net_code != second.net_code and (v_layers := _via_layers(first, board_layers)) & _via_layers(second, board_layers):
                err = _check_clearance(first_poly, _via_polygon(second), clearance_mm, tol,
                                       f"new via on net {second.net_code}")
                if err:
                    return False, err

    for track in new_tracks:
        track_poly = _track_polygon(track)
        for via in new_vias:
            if track.layer not in _via_layers(via, board_layers):
                continue
            if track.net_code != via.net_code:
                err = _check_clearance(track_poly, _via_polygon(via), clearance_mm, tol,
                                       f"new via on net {via.net_code}")
                if err:
                    return False, err

    keepout_polys: List[Tuple[Set[str], Polygon]] = []
    for z in board.zones:
        if z.is_keepout and z.outline and len(z.outline) >= 3:
            kp = Polygon(z.outline)
            if not kp.is_valid:
                kp = kp.buffer(0)
            keepout_polys.append((set(z.layers), kp))

    # Validate each new track
    for tr in new_tracks:
        tr_poly = _track_polygon(tr)

        if boundary_poly is not None:
            if not boundary_poly.contains(tr_poly):
                return False, f"Track on {tr.layer} extends outside board boundary"
            if boundary_poly.exterior.distance(tr_poly) < edge_clearance_mm - tol:
                return False, f"Track on {tr.layer} violates board edge clearance ({edge_clearance_mm:.3f}mm)"
        for eg in edge_geoms:
            if eg.distance(tr_poly) < edge_clearance_mm - tol:
                return False, f"Track on {tr.layer} violates Edge.Cuts clearance ({edge_clearance_mm:.3f}mm)"

        for k_layers, k_poly in keepout_polys:
            if (not k_layers or tr.layer in k_layers) and tr_poly.intersects(k_poly):
                return False, f"Track on {tr.layer} violates keepout zone"

        for otr in board.tracks:
            if otr.net_code != net_code and otr.layer == tr.layer:
                minx, miny, maxx, maxy = tr_poly.bounds
                ominx = min(otr.x1_mm, otr.x2_mm) - otr.width_mm / 2.0 - clearance_mm
                omaxx = max(otr.x1_mm, otr.x2_mm) + otr.width_mm / 2.0 + clearance_mm
                ominy = min(otr.y1_mm, otr.y2_mm) - otr.width_mm / 2.0 - clearance_mm
                omaxy = max(otr.y1_mm, otr.y2_mm) + otr.width_mm / 2.0 + clearance_mm
                if maxx < ominx or minx > omaxx or maxy < ominy or miny > omaxy:
                    continue
                err = _check_clearance(tr_poly, _track_polygon(otr), clearance_mm, tol, f"track on net {otr.net_code}")
                if err:
                    return False, err

        tr_minx, tr_miny, tr_maxx, tr_maxy = tr_poly.bounds
        pad_margin = max(clearance_mm, hole_clearance_mm)
        for reference, pad, (minx, miny, maxx, maxy), custom in pad_obstacles:
            if tr_maxx < minx - pad_margin or tr_minx > maxx + pad_margin or tr_maxy < miny - pad_margin or tr_miny > maxy + pad_margin:
                continue
            if pad.pad_type == "np_thru_hole" or (pad.drill_mm > 0 and pad.net_code == 0 and pad.width_mm <= pad.drill_mm + 1e-3):
                drill_poly = Point(pad.x_mm, pad.y_mm).buffer(pad.drill_mm / 2.0, quad_segs=16)
                if tr_poly.distance(drill_poly) < hole_clearance_mm - tol:
                    return False, f"Hole clearance violation against NPTH {reference}.{pad.pad_id}"
            if pad.net_code != net_code and _pad_on_layer(pad, tr.layer):
                err = _check_clearance(tr_poly, custom if custom is not None else _pad_polygon(pad), clearance_mm, tol, f"pad {reference}.{pad.pad_id}")
                if err:
                    return False, err

        for ov in board.vias:
            if ov.net_code != net_code and tr.layer in _via_layers(ov, board_layers):
                vr = ov.size_mm / 2.0 + clearance_mm + 0.1
                if tr_maxx < ov.x_mm - vr or tr_minx > ov.x_mm + vr or tr_maxy < ov.y_mm - vr or tr_miny > ov.y_mm + vr:
                    continue
                err = _check_clearance(tr_poly, _via_polygon(ov), clearance_mm, tol, f"via on net {ov.net_code}")
                if err:
                    return False, err

    # Validate each new via (and hole-to-hole against other new vias in the same route)
    for idx_v, via in enumerate(new_vias):
        for other_new_v in new_vias[idx_v + 1 :]:
            c_dist = math.hypot(via.x_mm - other_new_v.x_mm, via.y_mm - other_new_v.y_mm)
            h_dist = c_dist - (via.drill_mm / 2.0 + other_new_v.drill_mm / 2.0)
            if h_dist < hole_to_hole_mm - tol:
                return False, f"Hole-to-hole clearance violation ({h_dist:.3f}mm < {hole_to_hole_mm:.3f}mm) between new vias"
        via_poly = _via_polygon(via)
        v_layers = _via_layers(via, board_layers)

        if boundary_poly is not None:
            if not boundary_poly.contains(via_poly):
                return False, "Via extends outside board boundary"
            if boundary_poly.exterior.distance(via_poly) < edge_clearance_mm - tol:
                return False, f"Via violates board edge clearance ({edge_clearance_mm:.3f}mm)"
        for eg in edge_geoms:
            if eg.distance(via_poly) < edge_clearance_mm - tol:
                return False, f"Via violates Edge.Cuts clearance ({edge_clearance_mm:.3f}mm)"

        for k_layers, k_poly in keepout_polys:
            if (not k_layers or bool(v_layers & k_layers)) and via_poly.intersects(k_poly):
                return False, "Via violates keepout zone"

        for ov in board.vias:
            center_dist = math.hypot(via.x_mm - ov.x_mm, via.y_mm - ov.y_mm)
            hole_dist = center_dist - (via.drill_mm / 2.0 + ov.drill_mm / 2.0)
            if hole_dist < hole_to_hole_mm - tol:
                return False, f"Hole-to-hole clearance violation ({hole_dist:.3f}mm < {hole_to_hole_mm:.3f}mm) against via on net {ov.net_code}"
            if ov.net_code != net_code and (v_layers & _via_layers(ov, board_layers)):
                err = _check_clearance(via_poly, _via_polygon(ov), clearance_mm, tol, f"via on net {ov.net_code}")
                if err:
                    return False, err

        via_minx, via_miny, via_maxx, via_maxy = via_poly.bounds
        for otr in board.tracks:
            if otr.net_code != net_code and otr.layer in v_layers:
                ominx = min(otr.x1_mm, otr.x2_mm) - otr.width_mm / 2.0 - clearance_mm
                omaxx = max(otr.x1_mm, otr.x2_mm) + otr.width_mm / 2.0 + clearance_mm
                ominy = min(otr.y1_mm, otr.y2_mm) - otr.width_mm / 2.0 - clearance_mm
                omaxy = max(otr.y1_mm, otr.y2_mm) + otr.width_mm / 2.0 + clearance_mm
                if via_maxx < ominx or via_minx > omaxx or via_maxy < ominy or via_miny > omaxy:
                    continue
                err = _check_clearance(via_poly, _track_polygon(otr), clearance_mm, tol, f"track on net {otr.net_code}")
                if err:
                    return False, err

        pad_margin = max(clearance_mm, hole_to_hole_mm, hole_clearance_mm)
        for reference, pad, (minx, miny, maxx, maxy), custom in pad_obstacles:
            if via_maxx < minx - pad_margin or via_minx > maxx + pad_margin or via_maxy < miny - pad_margin or via_miny > maxy + pad_margin:
                continue
            if pad.drill_mm > 0:
                center_dist = math.hypot(via.x_mm - pad.x_mm, via.y_mm - pad.y_mm)
                hole_dist = center_dist - (via.drill_mm / 2.0 + pad.drill_mm / 2.0)
                if hole_dist < hole_to_hole_mm - tol:
                    return False, f"Hole-to-hole clearance violation ({hole_dist:.3f}mm < {hole_to_hole_mm:.3f}mm) against pad {reference}.{pad.pad_id}"
            if pad.pad_type == "np_thru_hole" or (pad.drill_mm > 0 and pad.net_code == 0 and pad.width_mm <= pad.drill_mm + 1e-3):
                drill_poly = Point(pad.x_mm, pad.y_mm).buffer(pad.drill_mm / 2.0, quad_segs=16)
                if via_poly.distance(drill_poly) < hole_clearance_mm - tol:
                    return False, f"Hole clearance violation against NPTH {reference}.{pad.pad_id}"
            if pad.net_code != net_code and ("*.Cu" in pad.layers or bool(v_layers & set(pad.layers))):
                err = _check_clearance(via_poly, custom if custom is not None else _pad_polygon(pad), clearance_mm, tol, f"pad {reference}.{pad.pad_id}")
                if err:
                    return False, err

    return True, ""


def validate_board_copper(
    board: PCBBoard,
    clearance_mm: Optional[float] = None,
    edge_clearance_mm: float = 0.30,
) -> Tuple[bool, List[str]]:
    """Validate all tracks and vias on a board against pads, other copper, keepouts, and boundaries."""
    eff_clearance = clearance_mm if clearance_mm is not None else board.design_rules.clearance_mm
    errors: List[str] = []

    # Temporarily validate each track and via against the rest of the board
    orig_tracks = list(board.tracks)
    orig_vias = list(board.vias)
    try:
        for i, tr in enumerate(orig_tracks):
            board.tracks = orig_tracks[:i] + orig_tracks[i + 1 :]
            ok, msg = validate_route(
                board, [tr], [], tr.net_code,
                clearance_mm=eff_clearance,
                edge_clearance_mm=edge_clearance_mm,
            )
            if not ok:
                errors.append(msg)
        board.tracks = orig_tracks
        for i, via in enumerate(orig_vias):
            board.vias = orig_vias[:i] + orig_vias[i + 1 :]
            ok, msg = validate_route(
                board, [], [via], via.net_code,
                clearance_mm=eff_clearance,
                edge_clearance_mm=edge_clearance_mm,
            )
            if not ok:
                errors.append(msg)
    finally:
        board.tracks = orig_tracks
        board.vias = orig_vias

    return len(errors) == 0, errors

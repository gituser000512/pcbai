"""Path simplification and KiCad TrackSegment / Via generation."""
from __future__ import annotations

import uuid
from typing import List, Tuple

try:
    from app.pcb.parser import TrackSegment, Via
except ImportError:
    from backend.app.pcb.parser import TrackSegment, Via

from .grid import RoutingGrid


def path_to_tracks_and_vias(
    grid: RoutingGrid,
    path: List[Tuple[int, int, int]],
    start_xy: Tuple[float, float],
    end_xy: Tuple[float, float],
    net_code: int,
    trace_width_mm: float = 0.25,
    via_size_mm: float = 0.6,
    via_drill_mm: float = 0.3,
) -> Tuple[List[TrackSegment], List[Via]]:
    """Convert a 3D grid path into simplified TrackSegments and Vias."""
    if not path:
        return [], []

    tracks: List[TrackSegment] = []
    vias: List[Via] = []

    # Split path into same-layer runs
    runs: List[Tuple[int, List[Tuple[int, int]]]] = []
    cur_layer = path[0][0]
    cur_pts: List[Tuple[int, int]] = [(path[0][1], path[0][2])]

    for l_idx, gx, gy in path[1:]:
        if l_idx == cur_layer:
            cur_pts.append((gx, gy))
        else:
            runs.append((cur_layer, cur_pts))
            wx, wy = grid.to_world(gx, gy)
            vias.append(
                Via(
                    x_mm=wx,
                    y_mm=wy,
                    size_mm=via_size_mm,
                    drill_mm=via_drill_mm,
                    layers=[grid.copper_stack[0], grid.copper_stack[-1]],
                    net_code=net_code,
                    uuid=str(uuid.uuid4()),
                )
            )
            cur_layer = l_idx
            cur_pts = [(gx, gy)]
    runs.append((cur_layer, cur_pts))

    for r_idx, (l_idx, pts) in enumerate(runs):
        if len(pts) < 2 and len(runs) == 1:
            # Single-point run: connect exact start_xy to end_xy if different
            if start_xy != end_xy:
                tracks.append(
                    TrackSegment(
                        x1_mm=start_xy[0],
                        y1_mm=start_xy[1],
                        x2_mm=end_xy[0],
                        y2_mm=end_xy[1],
                        width_mm=trace_width_mm,
                        layer=grid.layers[l_idx],
                        net_code=net_code,
                        uuid=str(uuid.uuid4()),
                    )
                )
            continue

        # Simplify collinear points
        simplified: List[Tuple[int, int]] = [pts[0]]
        for i in range(1, len(pts) - 1):
            dx1 = pts[i][0] - simplified[-1][0]
            dy1 = pts[i][1] - simplified[-1][1]
            dx2 = pts[i + 1][0] - pts[i][0]
            dy2 = pts[i + 1][1] - pts[i][1]
            if dx1 * dy2 != dy1 * dx2:
                simplified.append(pts[i])
        simplified.append(pts[-1])

        world_pts = [grid.to_world(gx, gy) for gx, gy in simplified]
        if r_idx == 0:
            world_pts[0] = start_xy
        if r_idx == len(runs) - 1:
            world_pts[-1] = end_xy

        layer_name = grid.layers[l_idx]
        for i in range(len(world_pts) - 1):
            x1, y1 = world_pts[i]
            x2, y2 = world_pts[i + 1]
            if abs(x1 - x2) < 1e-6 and abs(y1 - y2) < 1e-6:
                continue
            tracks.append(
                TrackSegment(
                    x1_mm=x1,
                    y1_mm=y1,
                    x2_mm=x2,
                    y2_mm=y2,
                    width_mm=trace_width_mm,
                    layer=layer_name,
                    net_code=net_code,
                    uuid=str(uuid.uuid4()),
                )
            )

    return tracks, vias

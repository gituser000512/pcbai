"""2-layer routing grid with copper obstacle and clearance marking."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Set, Tuple, Any

try:
    from app.pcb.parser import PCBBoard, Pad, TrackSegment, Via
except ImportError:
    from backend.app.pcb.parser import PCBBoard, Pad, TrackSegment, Via


class RoutingGrid:
    """Uniform 2D/multi-layer grid for deterministic A* routing."""

    def __init__(
        self,
        min_x: float,
        min_y: float,
        max_x: float,
        max_y: float,
        res_mm: float = 0.25,
        layers: Optional[List[str]] = None,
    ) -> None:
        self.min_x = min_x
        self.min_y = min_y
        self.max_x = max_x
        self.max_y = max_y
        self.res = res_mm
        self.layers = layers or ["F.Cu", "B.Cu"]
        self.copper_stack = self.layers
        self.layer_to_idx: Dict[str, int] = {l: i for i, l in enumerate(self.layers)}
        self.nx = max(2, int(math.ceil((max_x - min_x) / res_mm)) + 1)
        self.ny = max(2, int(math.ceil((max_y - min_y) / res_mm)) + 1)
        # 0 = free, >0 = net_code, -1 = keepout/blocked
        self.cells: List[List[List[int]]] = [
            [[0] * self.ny for _ in range(self.nx)] for _ in range(len(self.layers))
        ]
        # (x_mm, y_mm, drill_mm) for hole-to-hole clearance checks
        self.hole_positions: List[Tuple[float, float, float]] = []
        self.via_hole_blocked: List[List[bool]] = [[False] * self.ny for _ in range(self.nx)]
        self._large_drill_masks: Dict[float, List[List[bool]]] = {}
        self._via_offset_cache: Dict[Tuple[int, float], List[Tuple[int, int]]] = {}
        self.trace_width_mm: float = 0.25
        self.clearance_mm: float = 0.2
        self.edge_clearance_mm: float = 0.30

    def occupancy_snapshot(self) -> Dict[str, Any]:
        """Capture mutable occupancy for a reversible routing transaction.

        This is intentionally limited to occupancy, rather than rebuilding the
        grid from the whole board.  It preserves overlapping cells and hole
        reservations exactly, which is important when a rip-up is rejected.
        """
        return {
            "cells": [[col[:] for col in layer] for layer in self.cells],
            "hole_positions": list(self.hole_positions),
            "via_hole_blocked": [col[:] for col in self.via_hole_blocked],
        }

    def restore_occupancy(self, snapshot: Dict[str, Any]) -> None:
        """Rollback a snapshot produced by :meth:`occupancy_snapshot`."""
        self.cells = [[col[:] for col in layer] for layer in snapshot["cells"]]
        self.hole_positions = list(snapshot["hole_positions"])
        self.via_hole_blocked = [col[:] for col in snapshot["via_hole_blocked"]]
        self._large_drill_masks = {}

    def to_grid(self, x_mm: float, y_mm: float) -> Tuple[int, int]:
        gx = max(0, min(self.nx - 1, int(round((x_mm - self.min_x) / self.res))))
        gy = max(0, min(self.ny - 1, int(round((y_mm - self.min_y) / self.res))))
        return gx, gy

    def to_world(self, gx: int, gy: int) -> Tuple[float, float]:
        return (
            round(self.min_x + gx * self.res, 4),
            round(self.min_y + gy * self.res, 4),
        )

    def _set_cell(self, layer_idx: int, gx: int, gy: int, net_code: int) -> None:
        """Set cell value without allowing different-net clearance zones to overwrite each other."""
        cur = self.cells[layer_idx][gx][gy]
        if cur == 0 or cur == net_code:
            self.cells[layer_idx][gx][gy] = net_code
        elif net_code == -1 or cur > 0:
            self.cells[layer_idx][gx][gy] = -1

    def mark_rect(
        self,
        layer_idx: int,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        net_code: int,
    ) -> None:
        gx1, gy1 = self.to_grid(min(x1, x2), min(y1, y2))
        gx2, gy2 = self.to_grid(max(x1, x2), max(y1, y2))
        for gx in range(gx1, gx2 + 1):
            for gy in range(gy1, gy2 + 1):
                self._set_cell(layer_idx, gx, gy, net_code)

    def mark_rotated_rect(
        self,
        layer_idx: int,
        cx: float,
        cy: float,
        half_w: float,
        half_h: float,
        angle_deg: float,
        net_code: int,
    ) -> None:
        """Mark an arbitrarily rotated rectangle on the grid."""
        rad = math.radians(angle_deg)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        # Conservative axis-aligned bounding box of rotated rect
        bbox_hw = abs(half_w * cos_a) + abs(half_h * sin_a)
        bbox_hh = abs(half_w * sin_a) + abs(half_h * cos_a)
        gx1, gy1 = self.to_grid(cx - bbox_hw, cy - bbox_hh)
        gx2, gy2 = self.to_grid(cx + bbox_hw, cy + bbox_hh)
        for gx in range(gx1, gx2 + 1):
            wx = self.min_x + gx * self.res - cx
            for gy in range(gy1, gy2 + 1):
                wy = self.min_y + gy * self.res - cy
                # Inverse rotation to transform world point into pad-local coordinates
                lx = wx * cos_a + wy * sin_a
                ly = -wx * sin_a + wy * cos_a
                if abs(lx) <= half_w and abs(ly) <= half_h:
                    self._set_cell(layer_idx, gx, gy, net_code)

    def mark_polygon(
        self,
        layer_idx: int,
        outline: List[Tuple[float, float]],
        net_code: int,
        inflate_mm: float = 0.0,
    ) -> None:
        """Mark a polygon region on the grid using point-in-polygon."""
        from shapely.geometry import Polygon

        poly = Polygon(outline)
        if not poly.is_valid:
            poly = poly.buffer(0)
        self.mark_geometry(layer_idx, poly, net_code, inflate_mm)

    def mark_geometry(self, layer_idx: int, poly: Any, net_code: int, inflate_mm: float = 0.0) -> None:
        from shapely import intersects_xy, prepare

        if inflate_mm > 0:
            poly = poly.buffer(inflate_mm)
        if poly.is_empty:
            return
        prepare(poly)
        minx, miny, maxx, maxy = poly.bounds
        gx1, gy1 = self.to_grid(minx, miny)
        gx2, gy2 = self.to_grid(maxx, maxy)
        for gx in range(gx1, gx2 + 1):
            wx = self.min_x + gx * self.res
            for gy in range(gy1, gy2 + 1):
                wy = self.min_y + gy * self.res
                # Keepout boundaries are forbidden too.  ``contains`` excludes
                # boundary points, which could leave an exactly-aligned grid
                # cell routable and allow generated copper onto the boundary.
                if intersects_xy(poly, wx, wy):
                    self._set_cell(layer_idx, gx, gy, net_code)

    def mark_circle(
        self,
        layer_idx: int,
        cx: float,
        cy: float,
        radius: float,
        net_code: int,
    ) -> None:
        gx1, gy1 = self.to_grid(cx - radius, cy - radius)
        gx2, gy2 = self.to_grid(cx + radius, cy + radius)
        r2 = radius * radius
        for gx in range(gx1, gx2 + 1):
            wx = self.min_x + gx * self.res
            dx2 = (wx - cx) ** 2
            for gy in range(gy1, gy2 + 1):
                wy = self.min_y + gy * self.res
                if dx2 + (wy - cy) ** 2 <= r2:
                    self._set_cell(layer_idx, gx, gy, net_code)

    def release_owned_circle(
        self,
        layer_idx: int,
        cx: float,
        cy: float,
        radius: float,
        owner_nets: Set[int],
    ) -> None:
        """Release only cells owned by the supplied nets around an endpoint.

        Endpoint access is needed when routing a coupled centerline through the
        two pads.  It must never clear keepouts, board edges, or foreign copper;
        those are represented by ``-1`` or another positive net code.
        """
        gx1, gy1 = self.to_grid(cx - radius, cy - radius)
        gx2, gy2 = self.to_grid(cx + radius, cy + radius)
        r2 = radius * radius
        for gx in range(gx1, gx2 + 1):
            wx = self.min_x + gx * self.res
            dx2 = (wx - cx) ** 2
            for gy in range(gy1, gy2 + 1):
                wy = self.min_y + gy * self.res
                if dx2 + (wy - cy) ** 2 <= r2 and self.cells[layer_idx][gx][gy] in owner_nets:
                    self.cells[layer_idx][gx][gy] = 0

    def mark_segment(
        self,
        layer_idx: int,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        half_width: float,
        net_code: int,
    ) -> None:
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(math.ceil(dist / (self.res * 0.5))))
        for s in range(steps + 1):
            t = s / steps
            self.mark_circle(layer_idx, x1 + t * (x2 - x1), y1 + t * (y2 - y1), half_width, net_code)

    def is_passable(self, layer_idx: int, gx: int, gy: int, net_code: int) -> bool:
        if not (0 <= gx < self.nx and 0 <= gy < self.ny):
            return False
        val = self.cells[layer_idx][gx][gy]
        return val == 0 or val == net_code

    def mark_hole(self, x_mm: float, y_mm: float, drill_mm: float, default_via_drill_mm: float = 0.4) -> None:
        """Mark cells within hole-to-hole clearance of an existing drill hole."""
        self.hole_positions.append((x_mm, y_mm, drill_mm))
        self._large_drill_masks = {}
        self._mark_hole_mask(self.via_hole_blocked, x_mm, y_mm, drill_mm, default_via_drill_mm)

    def _mark_hole_mask(
        self, mask: List[List[bool]], x_mm: float, y_mm: float, drill_mm: float, via_drill_mm: float
    ) -> None:
        r = (drill_mm + via_drill_mm) / 2.0 + 0.25
        gx1, gy1 = self.to_grid(x_mm - r, y_mm - r)
        gx2, gy2 = self.to_grid(x_mm + r, y_mm + r)
        r2 = r * r
        for gx in range(gx1, gx2 + 1):
            dx2 = (self.min_x + gx * self.res - x_mm) ** 2
            for gy in range(gy1, gy2 + 1):
                if dx2 + (self.min_y + gy * self.res - y_mm) ** 2 < r2:
                    mask[gx][gy] = True

    def can_place_via(
        self,
        gx: int,
        gy: int,
        net_code: int,
        from_layer: int,
        to_layer: int,
        via_size_mm: float = 0.8,
        via_drill_mm: float = 0.4,
    ) -> bool:
        """Check whether a via at (gx, gy) satisfies copper, hole-to-hole, and edge clearances."""
        if not (0 <= gx < self.nx and 0 <= gy < self.ny):
            return False
        if self.via_hole_blocked[gx][gy]:
            return False
        if via_drill_mm > 0.4:
            mask = self._large_drill_masks.get(via_drill_mm)
            if mask is None:
                mask = [[False] * self.ny for _ in range(self.nx)]
                for x, y, drill in self.hole_positions:
                    self._mark_hole_mask(mask, x, y, drill, via_drill_mm)
                self._large_drill_masks[via_drill_mm] = mask
            if mask[gx][gy]:
                return False

        cells = self.cells
        active_layers = (cells[from_layer], cells[to_layer]) if len(cells) == 2 else cells
        for layer in active_layers:
            value = layer[gx][gy]
            if value != 0 and value != net_code:
                return False

        # Extra copper radius beyond trace_width_mm / 2.0
        extra_r = (via_size_mm - self.trace_width_mm) / 2.0
        if extra_r > 1e-4:
            cell_r = int(math.ceil(extra_r / self.res))
            r2 = extra_r * extra_r
            offsets = self._get_via_offsets(cell_r, r2)
            for dx, dy in offsets:
                nx = gx + dx
                ny = gy + dy
                if not (0 <= nx < self.nx and 0 <= ny < self.ny):
                    return False
                for layer in active_layers:
                    value = layer[nx][ny]
                    if value != 0 and value != net_code:
                        return False
        return True

    def _get_via_offsets(self, cell_r: int, r2: float) -> List[Tuple[int, int]]:
        cache = self._via_offset_cache
        key = (cell_r, r2)
        if key not in cache:
            pts: List[Tuple[int, int]] = []
            for dx in range(-cell_r, cell_r + 1):
                dx_mm = dx * self.res
                dx2 = dx_mm * dx_mm
                for dy in range(-cell_r, cell_r + 1):
                    if dx2 + (dy * self.res) ** 2 <= r2:
                        pts.append((dx, dy))
            cache[key] = pts
        return cache[key]

    @classmethod
    def from_board(
        cls,
        board: PCBBoard,
        res_mm: float = 0.25,
        clearance_mm: float = 0.2,
        trace_width_mm: float = 0.25,
        edge_clearance_mm: float = 0.30,
        allowed_layers: Optional[List[str]] = None,
    ) -> "RoutingGrid":
        layers = list(allowed_layers) if allowed_layers else (list(board.copper_layers) if board.copper_layers else ["F.Cu", "B.Cu"])
        b = board.boundary
        grid = cls(b.min_x, b.min_y, b.max_x, b.max_y, res_mm=res_mm, layers=layers)
        grid.copper_stack = board.copper_layers or grid.layers
        grid.trace_width_mm = trace_width_mm
        grid.clearance_mm = clearance_mm
        grid.edge_clearance_mm = edge_clearance_mm
        inflate = clearance_mm + trace_width_mm / 2.0

        # Mark pads (respecting shape, rotation, and NPTH hole clearance)
        for fp in board.footprints:
            for pad in fp.pads:
                if pad.drill_mm > 0:
                    grid.mark_hole(pad.x_mm, pad.y_mm, pad.drill_mm)
                if pad.pad_type == "np_thru_hole":
                    npth_r = pad.drill_mm / 2.0 + 0.25 + trace_width_mm / 2.0
                    for lyr in layers:
                        grid.mark_circle(grid.layer_to_idx[lyr], pad.x_mm, pad.y_mm, npth_r, -1)
                    continue
                pad_layers = layers if "*.Cu" in pad.layers else [l for l in pad.layers if l in grid.layer_to_idx]
                nc = pad.net_code if pad.net_code > 0 else -1
                shape = (pad.shape or "rect").lower()
                rot = getattr(pad, "angle_deg", getattr(pad, "rotation_deg", 0.0)) or 0.0
                hw = pad.width_mm / 2.0 + inflate
                hh = pad.height_mm / 2.0 + inflate
                for lyr in pad_layers:
                    li = grid.layer_to_idx[lyr]
                    if pad.custom_copper_geometry is not None:
                        grid.mark_geometry(li, pad.custom_copper_geometry, nc, inflate)
                    elif shape == "circle" or (shape == "oval" and abs(pad.width_mm - pad.height_mm) < 1e-4):
                        grid.mark_circle(li, pad.x_mm, pad.y_mm, max(hw, hh), nc)
                    elif abs(rot) > 1e-3:
                        grid.mark_rotated_rect(li, pad.x_mm, pad.y_mm, hw, hh, -rot, nc)
                    else:
                        grid.mark_rect(li, pad.x_mm - hw, pad.y_mm - hh, pad.x_mm + hw, pad.y_mm + hh, nc)

        # Mark existing tracks
        for tr in board.tracks:
            if tr.layer in grid.layer_to_idx:
                li = grid.layer_to_idx[tr.layer]
                grid.mark_segment(li, tr.x1_mm, tr.y1_mm, tr.x2_mm, tr.y2_mm, tr.width_mm / 2.0 + inflate, tr.net_code if tr.net_code > 0 else -1)

        # Mark existing vias (through-vias span all copper layers)
        for via in board.vias:
            grid.mark_hole(via.x_mm, via.y_mm, via.drill_mm)
            is_through = "*.Cu" in via.layers or len(via.layers) == 2
            for lyr in layers:
                if is_through or lyr in via.layers:
                    li = grid.layer_to_idx[lyr]
                    grid.mark_circle(li, via.x_mm, via.y_mm, via.size_mm / 2.0 + inflate, via.net_code if via.net_code > 0 else -1)

        # Mark keepout zones using exact polygon
        for z in getattr(board, "zones", []):
            if z.is_keepout and z.outline and len(z.outline) >= 3:
                target_layers = layers if not z.layers else [l for l in z.layers if l in grid.layer_to_idx]
                for lyr in target_layers:
                    grid.mark_polygon(grid.layer_to_idx[lyr], z.outline, -1, inflate_mm=trace_width_mm / 2.0 + 0.05)

        # Mark Edge.Cuts geometry (board outline & footprint-local cutouts)
        from .validator import edge_cut_geometries
        edge_inflate = edge_clearance_mm + trace_width_mm / 2.0
        if b is not None and b.width > 0 and b.height > 0:
            for li in range(len(layers)):
                grid.mark_segment(li, b.min_x, b.min_y, b.max_x, b.min_y, edge_inflate, -1)
                grid.mark_segment(li, b.max_x, b.min_y, b.max_x, b.max_y, edge_inflate, -1)
                grid.mark_segment(li, b.max_x, b.max_y, b.min_x, b.max_y, edge_inflate, -1)
                grid.mark_segment(li, b.min_x, b.max_y, b.min_x, b.min_y, edge_inflate, -1)
        for eg in edge_cut_geometries(board):
            coords = list(eg.coords)
            for i in range(len(coords) - 1):
                x1, y1 = coords[i]
                x2, y2 = coords[i + 1]
                for li in range(len(layers)):
                    grid.mark_segment(li, x1, y1, x2, y2, edge_inflate, -1)

        return grid

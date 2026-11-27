"""2-layer routing grid with copper obstacle and clearance marking."""
from __future__ import annotations

import math
from typing import Dict, List, Set, Tuple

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
        self.layer_to_idx: Dict[str, int] = {l: i for i, l in enumerate(self.layers)}
        self.nx = max(2, int(math.ceil((max_x - min_x) / res_mm)) + 1)
        self.ny = max(2, int(math.ceil((max_y - min_y) / res_mm)) + 1)
        # 0 = free, >0 = net_code, -1 = keepout/blocked
        self.cells: List[List[List[int]]] = [
            [[0] * self.ny for _ in range(self.nx)] for _ in range(len(self.layers))
        ]

    def to_grid(self, x_mm: float, y_mm: float) -> Tuple[int, int]:
        gx = max(0, min(self.nx - 1, int(round((x_mm - self.min_x) / self.res))))
        gy = max(0, min(self.ny - 1, int(round((y_mm - self.min_y) / self.res))))
        return gx, gy

    def to_world(self, gx: int, gy: int) -> Tuple[float, float]:
        return (
            round(self.min_x + gx * self.res, 4),
            round(self.min_y + gy * self.res, 4),
        )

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
        grid = self.cells[layer_idx]
        for gx in range(gx1, gx2 + 1):
            col = grid[gx]
            for gy in range(gy1, gy2 + 1):
                col[gy] = net_code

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
        grid = self.cells[layer_idx]
        for gx in range(gx1, gx2 + 1):
            wx = self.min_x + gx * self.res
            dx2 = (wx - cx) ** 2
            col = grid[gx]
            for gy in range(gy1, gy2 + 1):
                wy = self.min_y + gy * self.res
                if dx2 + (wy - cy) ** 2 <= r2:
                    col[gy] = net_code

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
        layers = allowed_layers or [l for l in board.copper_layers if l in ("F.Cu", "B.Cu")] or ["F.Cu", "B.Cu"]
        b = board.boundary
        grid = cls(b.min_x, b.min_y, b.max_x, b.max_y, res_mm=res_mm, layers=layers)
        inflate = clearance_mm + trace_width_mm / 2.0

        # Mark pads
        for fp in board.footprints:
            for pad in fp.pads:
                pad_layers = layers if "*.Cu" in pad.layers else [l for l in pad.layers if l in grid.layer_to_idx]
                hw = pad.width_mm / 2.0 + inflate
                hh = pad.height_mm / 2.0 + inflate
                for lyr in pad_layers:
                    li = grid.layer_to_idx[lyr]
                    grid.mark_rect(li, pad.x_mm - hw, pad.y_mm - hh, pad.x_mm + hw, pad.y_mm + hh, pad.net_code if pad.net_code > 0 else -1)

        # Mark existing tracks
        for tr in board.tracks:
            if tr.layer in grid.layer_to_idx:
                li = grid.layer_to_idx[tr.layer]
                grid.mark_segment(li, tr.x1_mm, tr.y1_mm, tr.x2_mm, tr.y2_mm, tr.width_mm / 2.0 + inflate, tr.net_code if tr.net_code > 0 else -1)

        # Mark existing vias
        for via in board.vias:
            for lyr in layers:
                if "*.Cu" in via.layers or lyr in via.layers:
                    li = grid.layer_to_idx[lyr]
                    grid.mark_circle(li, via.x_mm, via.y_mm, via.size_mm / 2.0 + inflate, via.net_code if via.net_code > 0 else -1)

        # Mark keepout zones
        for z in getattr(board, "zones", []):
            if z.is_keepout and z.outline:
                xs = [p[0] for p in z.outline]
                ys = [p[1] for p in z.outline]
                for lyr in z.layers:
                    if lyr in grid.layer_to_idx:
                        grid.mark_rect(grid.layer_to_idx[lyr], min(xs), min(ys), max(xs), max(ys), -1)

        # Mark Edge.Cuts geometry (board outline & footprint-local cutouts)
        from .validator import edge_cut_geometries
        edge_inflate = edge_clearance_mm + trace_width_mm / 2.0
        for eg in edge_cut_geometries(board):
            coords = list(eg.coords)
            for i in range(len(coords) - 1):
                x1, y1 = coords[i]
                x2, y2 = coords[i + 1]
                for li in range(len(layers)):
                    grid.mark_segment(li, x1, y1, x2, y2, edge_inflate, -1)

        return grid

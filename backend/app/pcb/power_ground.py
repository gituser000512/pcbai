"""Power and ground plane/zone engineering with outline vs. filled-copper distinction."""
from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

try:
    from app.pcb.parser import CopperZone, PCBBoard, ZonePolygon
except ImportError:
    from backend.app.pcb.parser import CopperZone, PCBBoard, ZonePolygon


@dataclass
class ThermalReliefConfig:
    connect_pads: str = "thermal"  # "thermal" | "solid" | "none"
    thermal_gap_mm: float = 0.5
    thermal_bridge_width_mm: float = 0.5


@dataclass
class ZoneConfig:
    net_code: int
    net_name: str
    layers: List[str]
    clearance_mm: float = 0.3
    min_thickness_mm: float = 0.25
    edge_clearance_mm: float = 0.5
    thermal: ThermalReliefConfig = field(default_factory=ThermalReliefConfig)
    keepout_rects: List[Tuple[float, float, float, float]] = field(default_factory=list)
    fill_copper: bool = False


def _board_bounds(board: PCBBoard) -> Tuple[float, float, float, float]:
    edge = getattr(board, "board_edge", None)
    if edge is not None and getattr(edge, "width", 0) > 0 and getattr(edge, "height", 0) > 0:
        return (edge.min_x, edge.min_y, edge.max_x, edge.max_y)
    pts = list(getattr(board, "board_outline", []) or [])
    if pts:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))
    for fp in board.footprints:
        pts.append((fp.x_mm, fp.y_mm))
    if not pts:
        return (0.0, 0.0, 50.0, 50.0)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs) - 5.0, min(ys) - 5.0, max(xs) + 5.0, max(ys) + 5.0)


def _inset_rect(
    bounds: Tuple[float, float, float, float],
    inset_mm: float,
) -> List[Tuple[float, float]]:
    xmin, ymin, xmax, ymax = bounds
    x0 = round(xmin + inset_mm, 4)
    y0 = round(ymin + inset_mm, 4)
    x1 = round(xmax - inset_mm, 4)
    y1 = round(ymax - inset_mm, 4)
    if x1 <= x0 or y1 <= y0:
        raise ValueError("Board area too small for requested edge clearance")
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def create_copper_zone(
    board: PCBBoard,
    config: ZoneConfig,
) -> Tuple[PCBBoard, CopperZone]:
    """Create a board-boundary-aware, keepout-aware CopperZone on ``board``."""
    work_board = copy.deepcopy(board)
    bounds = _board_bounds(work_board)
    outline = _inset_rect(bounds, config.edge_clearance_mm)

    holes: List[List[Tuple[float, float]]] = []
    for kxmin, kymin, kxmax, kymax in config.keepout_rects:
        holes.append([
            (round(kxmin - config.clearance_mm, 4), round(kymin - config.clearance_mm, 4)),
            (round(kxmax + config.clearance_mm, 4), round(kymin - config.clearance_mm, 4)),
            (round(kxmax + config.clearance_mm, 4), round(kymax + config.clearance_mm, 4)),
            (round(kxmin - config.clearance_mm, 4), round(kymax + config.clearance_mm, 4)),
        ])

    filled_polygons: List[ZonePolygon] = []
    if config.fill_copper:
        for lyr in config.layers:
            filled_polygons.append(
                ZonePolygon(layer=lyr, points=list(outline), holes=list(holes))
            )

    zone = CopperZone(
        zone_id=f"zone_{uuid.uuid4().hex[:8]}",
        net_code=config.net_code,
        net_name=config.net_name,
        layers=list(config.layers),
        outline=outline,
        filled_polygons=filled_polygons,
        clearance_mm=config.clearance_mm,
        min_thickness_mm=config.min_thickness_mm,
    )
    work_board.zones.append(zone)
    return work_board, zone


def configure_ground_plane(
    board: PCBBoard,
    net_code: int,
    net_name: str = "GND",
    layers: Optional[List[str]] = None,
    clearance_mm: float = 0.3,
    edge_clearance_mm: float = 0.5,
    fill_copper: bool = False,
    keepout_rects: Optional[List[Tuple[float, float, float, float]]] = None,
) -> Tuple[PCBBoard, CopperZone]:
    """Configure a ground plane zone on the specified copper layers."""
    target_layers = layers or (["In1.Cu"] if "In1.Cu" in board.layers else ["B.Cu"])
    cfg = ZoneConfig(
        net_code=net_code,
        net_name=net_name,
        layers=target_layers,
        clearance_mm=clearance_mm,
        edge_clearance_mm=edge_clearance_mm,
        keepout_rects=list(keepout_rects or []),
        fill_copper=fill_copper,
    )
    return create_copper_zone(board, cfg)


def configure_power_plane(
    board: PCBBoard,
    net_code: int,
    net_name: str = "VCC",
    layers: Optional[List[str]] = None,
    clearance_mm: float = 0.3,
    edge_clearance_mm: float = 0.5,
    fill_copper: bool = False,
    keepout_rects: Optional[List[Tuple[float, float, float, float]]] = None,
) -> Tuple[PCBBoard, CopperZone]:
    """Configure a power plane zone on the specified copper layers."""
    target_layers = layers or (["In2.Cu"] if "In2.Cu" in board.layers else ["F.Cu"])
    cfg = ZoneConfig(
        net_code=net_code,
        net_name=net_name,
        layers=target_layers,
        clearance_mm=clearance_mm,
        edge_clearance_mm=edge_clearance_mm,
        keepout_rects=list(keepout_rects or []),
        fill_copper=fill_copper,
    )
    return create_copper_zone(board, cfg)


def _point_in_poly(x: float, y: float, poly: List[Tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def validate_zone_connectivity(board: PCBBoard, zone: CopperZone) -> Dict[str, Any]:
    """Validate zone fill state and pad connectivity.

    Never claims electrical connectivity through an unfilled zone.
    """
    is_filled = len(zone.filled_polygons) > 0
    net_pads = [
        pad
        for fp in board.footprints
        for pad in fp.pads
        if pad.net_code == zone.net_code
    ]
    if not is_filled:
        return {
            "zone_id": zone.zone_id,
            "net_code": zone.net_code,
            "is_filled": False,
            "connected_pads": 0,
            "total_net_pads": len(net_pads),
            "electrically_connected": False,
            "reason": "Zone has outline only and no verified filled copper polygons.",
        }

    connected = 0
    for pad in net_pads:
        for poly in zone.filled_polygons:
            if poly.layer in pad.layers or "*.Cu" in pad.layers:
                in_outer = _point_in_poly(pad.x_mm, pad.y_mm, poly.points)
                in_hole = any(_point_in_poly(pad.x_mm, pad.y_mm, h) for h in poly.holes)
                if in_outer and not in_hole:
                    connected += 1
                    break

    return {
        "zone_id": zone.zone_id,
        "net_code": zone.net_code,
        "is_filled": True,
        "connected_pads": connected,
        "total_net_pads": len(net_pads),
        "electrically_connected": connected > 0,
    }


def zone_to_kicad_sexp(zone: CopperZone, thermal: Optional[ThermalReliefConfig] = None) -> str:
    """Serialize a CopperZone to KiCad S-expression format."""
    t = thermal or ThermalReliefConfig()
    layers_str = " ".join(f'"{l}"' for l in zone.layers)
    pts_str = " ".join(f"(xy {x} {y})" for x, y in zone.outline)
    filled_blocks = []
    for fp in zone.filled_polygons:
        fpts = " ".join(f"(xy {x} {y})" for x, y in fp.points)
        filled_blocks.append(f'  (filled_polygon (layer "{fp.layer}") (pts {fpts}))')
    filled_str = ("\n" + "\n".join(filled_blocks)) if filled_blocks else ""
    return (
        f'(zone (net {zone.net_code}) (net_name "{zone.net_name}") (layers {layers_str})\n'
        f'  (connect_pads {t.connect_pads} (clearance {zone.clearance_mm}))\n'
        f'  (min_thickness {zone.min_thickness_mm})\n'
        f'  (fill yes (thermal_gap {t.thermal_gap_mm}) (thermal_bridge_width {t.thermal_bridge_width_mm}))\n'
        f'  (polygon (pts {pts_str})){filled_str}\n)'
    )

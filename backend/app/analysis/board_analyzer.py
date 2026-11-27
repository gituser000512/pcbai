"""
Board Analyzer Module.
Extracts deep metrics, component lists, layer stacks, nets, and unconnected connections.
"""
from __future__ import annotations
import math
from typing import Dict, Any, List, Tuple
from backend.app.pcb.parser import KiCadPCB
from backend.app.pcb.models import Point, Pad


def analyze_board(board: KiCadPCB) -> Dict[str, Any]:
    """
    Performs comprehensive structural and electrical analysis of a KiCad PCB.
    """
    # 1. Dimensions and Outline
    width = board.outline.width
    height = board.outline.height
    area_mm2 = round(width * height, 2)

    # 2. Components
    components_data = []
    smd_count = 0
    tht_count = 0
    for fp in board.footprints:
        is_smd = any(p.pad_type == "smd" for p in fp.pads)
        if is_smd:
            smd_count += 1
        else:
            tht_count += 1

        components_data.append({
            "reference": fp.reference,
            "value": fp.value,
            "library_id": fp.library_id,
            "layer": fp.layer,
            "position": {"x": fp.at.x, "y": fp.at.y},
            "rotation": fp.rotation,
            "pad_count": len(fp.pads),
            "is_locked": fp.is_locked,
            "is_smd": is_smd
        })

    # 3. Nets & Connectivity
    nets_data = []
    total_connections_needed = 0
    unconnected_connections = []

    # Map pads by net
    net_to_pads: Dict[int, List[Tuple[str, Pad]]] = {}
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net_id > 0:
                net_to_pads.setdefault(pad.net_id, []).append((fp.reference, pad))

    # Calculate rat's nest distance and unconnected pairs per net
    total_ratsnest_length = 0.0

    for nid, net in board.nets.items():
        if nid == 0:
            continue
        pads_with_ref = net_to_pads.get(nid, [])
        pin_count = len(pads_with_ref)

        if pin_count <= 1:
            nets_data.append({
                "id": nid,
                "name": net.name,
                "pin_count": pin_count,
                "routed_length_mm": 0.0,
                "ratsnest_length_mm": 0.0,
                "status": "trivial"
            })
            continue

        # Required connections for MST / spanning tree is (N - 1)
        needed = pin_count - 1
        total_connections_needed += needed

        # Calculate MST length for the unrouted pins
        net_ratsnest_len = 0.0
        points = [p.at for _, p in pads_with_ref]
        # Kruskal or Prim for pins MST
        unvisited = list(range(1, len(points)))
        visited = [0]
        while unvisited:
            best_dist = float("inf")
            best_u, best_v = -1, -1
            for v in visited:
                for u in unvisited:
                    d = points[v].distance_to(points[u])
                    if d < best_dist:
                        best_dist = d
                        best_u = u
                        best_v = v
            net_ratsnest_len += best_dist
            unconnected_connections.append({
                "net_id": nid,
                "net_name": net.name,
                "from": {"ref": pads_with_ref[best_v][0], "pad": pads_with_ref[best_v][1].number, "x": points[best_v].x, "y": points[best_v].y},
                "to": {"ref": pads_with_ref[best_u][0], "pad": pads_with_ref[best_u][1].number, "x": points[best_u].x, "y": points[best_u].y},
                "distance_mm": round(best_dist, 3)
            })
            visited.append(best_u)
            unvisited.remove(best_u)

        total_ratsnest_length += net_ratsnest_len

        # Actual routed length for this net
        routed_len = sum(trk.length for trk in board.tracks if trk.net_id == nid)

        nets_data.append({
            "id": nid,
            "name": net.name,
            "pin_count": pin_count,
            "routed_length_mm": round(routed_len, 3),
            "ratsnest_length_mm": round(net_ratsnest_len, 3),
            "status": "routed" if routed_len > 0 and routed_len >= net_ratsnest_len * 0.8 else "unrouted"
        })

    # Existing tracks and vias
    total_wire_length = sum(trk.length for trk in board.tracks)
    via_count = len(board.vias)

    return {
        "dimensions": {
            "min_x": board.outline.min_x,
            "min_y": board.outline.min_y,
            "max_x": board.outline.max_x,
            "max_y": board.outline.max_y,
            "width_mm": width,
            "height_mm": height,
            "area_mm2": area_mm2
        },
        "layers": {
            "copper_layers": board.copper_layers,
            "copper_layer_count": len(board.copper_layers),
            "total_layers": len(board.all_layers)
        },
        "components": {
            "total_count": len(board.footprints),
            "smd_count": smd_count,
            "tht_count": tht_count,
            "items": components_data
        },
        "nets": {
            "total_count": len(board.nets),
            "routable_net_count": len([n for n in nets_data if n["pin_count"] >= 2]),
            "total_connections_needed": total_connections_needed,
            "ratsnest_length_mm": round(total_ratsnest_length, 3),
            "items": nets_data
        },
        "unconnected_connections": unconnected_connections,
        "existing_routing": {
            "track_count": len(board.tracks),
            "total_length_mm": round(total_wire_length, 3),
            "via_count": via_count
        }
    }

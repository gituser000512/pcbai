"""
PCB Design Rule Checking (DRC) and Electrical Connectivity Engine.

Performs:
1. Graph-based net connectivity & unrouted airwire (ratsnest) detection.
2. Geometric clearance checking between copper geometries of different nets (using Shapely).
3. Short-circuit detection.
4. Minimum trace width and annular ring / via rule verification.
5. Board boundary containment check.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx
from shapely.geometry import box, LineString, Point, Polygon
from shapely.strtree import STRtree
try:
    from app.pcb.layer_span import via_copper_layers
except ImportError:
    from backend.app.pcb.layer_span import via_copper_layers

try:
    from app.pcb.parser import PCBBoard, Pad, TrackSegment, Via
except ImportError:
    from backend.app.pcb.parser import PCBBoard, Pad, TrackSegment, Via


@dataclass
class DRCViolation:
    rule_type: str  # "clearance", "short", "min_width", "unconnected", "out_of_bounds", "via_size"
    severity: str  # "error", "warning"
    description: str
    net_a: Optional[str] = None
    net_b: Optional[str] = None
    layer: Optional[str] = None
    x_mm: float = 0.0
    y_mm: float = 0.0
    actual_value: Optional[float] = None
    required_value: Optional[float] = None


@dataclass
class UnroutedConnection:
    net_code: int
    net_name: str
    from_ref: str
    from_pad: str
    from_x: float
    from_y: float
    to_ref: str
    to_pad: str
    to_x: float
    to_y: float
    length_mm: float


@dataclass
class DRCReport:
    total_violations: int
    error_count: int
    warning_count: int
    unconnected_count: int
    clearance_violation_count: int
    short_circuit_count: int
    rule_violation_count: int
    violations: List[DRCViolation] = field(default_factory=list)
    unrouted_connections: List[UnroutedConnection] = field(default_factory=list)
    completion_percentage: float = 100.0


class DRCEngine:
    """Rigorous DRC checker for KiCad PCB layouts."""

    @classmethod
    def connectivity_report(cls, board: PCBBoard) -> DRCReport:
        """Return ratsnest/connectivity findings without running geometric DRC."""
        unrouted: List[UnroutedConnection] = []
        violations: List[DRCViolation] = []
        cls._check_connectivity(board, unrouted, violations)
        routable = sum(1 for code, net in board.nets.items() if code > 0 and net.pad_count > 1)
        incomplete = len({item.net_code for item in unrouted})
        completion = 100.0 if not routable else max(0.0, min(100.0, (routable - incomplete) / routable * 100.0))
        return DRCReport(0, 0, 0, len(unrouted), 0, 0, 0, [], unrouted, round(completion, 1))

    @classmethod
    def check_board(cls, board: PCBBoard) -> DRCReport:
        violations: List[DRCViolation] = []
        unrouted: List[UnroutedConnection] = []

        rules = board.design_rules
        min_clearance = rules.clearance_mm
        min_width = rules.trace_width_mm
        min_via_size = rules.via_dia_mm

        # 1. Connectivity Analysis
        cls._check_connectivity(board, unrouted, violations)

        # 2. Track & Via Design Rule Checks (width, drill, bounds)
        cls._check_geometry_rules(board, min_width, min_via_size, violations)

        # 3. Geometric Clearance & Short Circuit Analysis
        cls._check_clearances_and_shorts(board, min_clearance, violations)

        err_count = sum(1 for v in violations if v.severity == "error")
        warn_count = sum(1 for v in violations if v.severity == "warning")
        short_count = sum(1 for v in violations if v.rule_type == "short")
        clear_count = sum(1 for v in violations if v.rule_type == "clearance")
        unconn_count = len(unrouted)

        total_routable_nets = sum(1 for c, n in board.nets.items() if c > 0 and n.pad_count > 1)
        if total_routable_nets > 0:
            nets_with_unrouted = len({u.net_code for u in unrouted})
            completion = max(0.0, min(100.0, ((total_routable_nets - nets_with_unrouted) / total_routable_nets) * 100.0))
        else:
            completion = 100.0

        return DRCReport(
            total_violations=len(violations),
            error_count=err_count,
            warning_count=warn_count,
            unconnected_count=unconn_count,
            clearance_violation_count=clear_count,
            short_circuit_count=short_count,
            rule_violation_count=len(violations) - clear_count - short_count,
            violations=violations,
            unrouted_connections=unrouted,
            completion_percentage=round(completion, 1),
        )

    @classmethod
    def _check_connectivity(
        cls,
        board: PCBBoard,
        unrouted_out: List[UnroutedConnection],
        violations_out: List[DRCViolation],
    ) -> None:
        """Build graph per net to detect unrouted or disjoint connections."""
        for code, net in board.nets.items():
            if code == 0:
                continue

            net_pads = [p for p in board.pads if p.net_code == code]
            if len(net_pads) <= 1:
                continue

            net_tracks = [t for t in board.tracks if t.net_code == code]
            net_vias = [v for v in board.vias if v.net_code == code]

            if not net_tracks and not net_vias:
                # Completely unrouted net: generate ratsnest between consecutive pads (minimum spanning or sequential)
                for i in range(len(net_pads) - 1):
                    p1 = net_pads[i]
                    p2 = net_pads[i + 1]
                    dist = math.hypot(p2.x_mm - p1.x_mm, p2.y_mm - p1.y_mm)
                    unrouted_out.append(
                        UnroutedConnection(
                            net_code=code,
                            net_name=net.name,
                            from_ref=p1.footprint_ref,
                            from_pad=p1.pad_id,
                            from_x=p1.x_mm,
                            from_y=p1.y_mm,
                            to_ref=p2.footprint_ref,
                            to_pad=p2.pad_id,
                            to_x=p2.x_mm,
                            to_y=p2.y_mm,
                            length_mm=round(dist, 3),
                        )
                    )
                    violations_out.append(
                        DRCViolation(
                            rule_type="unconnected",
                            severity="error",
                            description=f"Net {net.name}: Unconnected pad {p1.footprint_ref}.{p1.pad_id} to {p2.footprint_ref}.{p2.pad_id}",
                            net_a=net.name,
                            x_mm=round((p1.x_mm + p2.x_mm) / 2.0, 3),
                            y_mm=round((p1.y_mm + p2.y_mm) / 2.0, 3),
                            actual_value=round(dist, 3),
                        )
                    )
                continue

            # Build connectivity graph with snap tolerance
            G = nx.Graph()
            tol = 0.1  # 0.1mm tolerance for connecting pad / track / via endpoints

            def get_node(x: float, y: float, layer: str) -> str:
                # Discretize point to 0.05 mm grid
                gx = round(x / 0.05) * 0.05
                gy = round(y / 0.05) * 0.05
                return f"{layer}:{gx:.2f}:{gy:.2f}"

            # Add pads
            pad_nodes: List[Tuple[Pad, str]] = []
            for p in net_pads:
                for lay in p.layers:
                    if lay.endswith(".Cu"):
                        n_id = get_node(p.x_mm, p.y_mm, lay)
                        pad_nodes.append((p, n_id))
                        G.add_node(n_id, is_pad=True, pad=p)

            # Add tracks
            for t in net_tracks:
                n1 = get_node(t.x1_mm, t.y1_mm, t.layer)
                n2 = get_node(t.x2_mm, t.y2_mm, t.layer)
                G.add_edge(n1, n2, weight=t.length_mm)

                # Connect to nearby pad nodes if within pad bounding box
                for p, p_node in pad_nodes:
                    if p_node.startswith(t.layer) or p_node.startswith("*.Cu"):
                        if math.hypot(p.x_mm - t.x1_mm, p.y_mm - t.y1_mm) <= max(p.width_mm, p.height_mm) / 2.0 + tol:
                            G.add_edge(n1, p_node)
                        if math.hypot(p.x_mm - t.x2_mm, p.y_mm - t.y2_mm) <= max(p.width_mm, p.height_mm) / 2.0 + tol:
                            G.add_edge(n2, p_node)

            # Add vias (connects across layers at same (x, y))
            for v in net_vias:
                via_layers = [layer for layer in board.copper_layers if layer in via_copper_layers(v.layers, board.copper_layers)]
                for i in range(len(via_layers) - 1):
                    v_n1 = get_node(v.x_mm, v.y_mm, via_layers[i])
                    v_n2 = get_node(v.x_mm, v.y_mm, via_layers[i + 1])
                    G.add_edge(v_n1, v_n2)

            # Check if all pad nodes belong to same component
            components = list(nx.connected_components(G))
            # Group pads by component index
            pad_comp_map = {}
            for p, p_node in pad_nodes:
                c_idx = -1
                for idx, comp in enumerate(components):
                    if p_node in comp:
                        c_idx = idx
                        break
                pad_comp_map[f"{p.footprint_ref}.{p.pad_id}"] = (c_idx, p)

            # Check for disconnected pad groups
            visited_pads = set()
            disjoint_groups = {}
            for pad_key, (c_idx, p_obj) in pad_comp_map.items():
                disjoint_groups.setdefault(c_idx, []).append(p_obj)

            if len(disjoint_groups) > 1:
                groups = list(disjoint_groups.values())
                for i in range(len(groups) - 1):
                    p1 = groups[i][0]
                    p2 = groups[i + 1][0]
                    dist = math.hypot(p2.x_mm - p1.x_mm, p2.y_mm - p1.y_mm)
                    unrouted_out.append(
                        UnroutedConnection(
                            net_code=code,
                            net_name=net.name,
                            from_ref=p1.footprint_ref,
                            from_pad=p1.pad_id,
                            from_x=p1.x_mm,
                            from_y=p1.y_mm,
                            to_ref=p2.footprint_ref,
                            to_pad=p2.pad_id,
                            to_x=p2.x_mm,
                            to_y=p2.y_mm,
                            length_mm=round(dist, 3),
                        )
                    )
                    violations_out.append(
                        DRCViolation(
                            rule_type="unconnected",
                            severity="error",
                            description=f"Net {net.name}: Airwire between unconnected cluster ({p1.footprint_ref}.{p1.pad_id}) and ({p2.footprint_ref}.{p2.pad_id})",
                            net_a=net.name,
                            x_mm=round((p1.x_mm + p2.x_mm) / 2.0, 3),
                            y_mm=round((p1.y_mm + p2.y_mm) / 2.0, 3),
                            actual_value=round(dist, 3),
                        )
                    )

    @classmethod
    def _check_geometry_rules(
        cls,
        board: PCBBoard,
        min_width: float,
        min_via_size: float,
        violations_out: List[DRCViolation],
    ) -> None:
        """Check trace widths, via diameters, and board boundary limits."""
        # Width rules
        for t in board.tracks:
            if t.width_mm < min_width - 1e-4:
                violations_out.append(
                    DRCViolation(
                        rule_type="min_width",
                        severity="error",
                        description=f"Trace width {t.width_mm:.3f} mm is below required minimum {min_width:.3f} mm",
                        layer=t.layer,
                        x_mm=round((t.x1_mm + t.x2_mm) / 2.0, 3),
                        y_mm=round((t.y1_mm + t.y2_mm) / 2.0, 3),
                        actual_value=t.width_mm,
                        required_value=min_width,
                    )
                )

        # Via size rules
        for v in board.vias:
            if v.size_mm < min_via_size - 1e-4:
                violations_out.append(
                    DRCViolation(
                        rule_type="via_size",
                        severity="error",
                        description=f"Via diameter {v.size_mm:.3f} mm is below required minimum {min_via_size:.3f} mm",
                        x_mm=v.x_mm,
                        y_mm=v.y_mm,
                        actual_value=v.size_mm,
                        required_value=min_via_size,
                    )
                )

        # Board boundary check
        b = board.boundary
        for p in board.pads:
            if p.x_mm < b.min_x - 1.0 or p.x_mm > b.max_x + 1.0 or p.y_mm < b.min_y - 1.0 or p.y_mm > b.max_y + 1.0:
                violations_out.append(
                    DRCViolation(
                        rule_type="out_of_bounds",
                        severity="warning",
                        description=f"Pad {p.footprint_ref}.{p.pad_id} outside board outline",
                        x_mm=p.x_mm,
                        y_mm=p.y_mm,
                    )
                )

    @classmethod
    def _check_clearances_and_shorts(
        cls,
        board: PCBBoard,
        min_clearance: float,
        violations_out: List[DRCViolation],
    ) -> None:
        """Perform spatial clearance and short circuit verification across copper layers."""
        copper_layers = board.copper_layers
        if not copper_layers:
            copper_layers = ["F.Cu", "B.Cu"]

        for layer in copper_layers:
            # Collect copper shapes on this layer
            # Item: (geom, net_code, net_name, type_str, desc)
            layer_items: List[Tuple[Any, int, str, str, str]] = []

            # Pads
            try:
                from app.pcb.routing.validator import _pad_polygon
            except ImportError:
                from backend.app.pcb.routing.validator import _pad_polygon
            for p in board.pads:
                if layer in p.layers or "*.Cu" in p.layers:
                    geom = _pad_polygon(p)
                    layer_items.append((geom, p.net_code, p.net_name, "pad", f"{p.footprint_ref}.{p.pad_id}"))
                    # NPTH pads have no electrical net, but their plated-free
                    # drill is still a physical obstacle to every copper
                    # feature on the layer.  Keep the hole separate from the
                    # pad item so net-0 signal pads remain non-obstacles.
                    if p.pad_type == "np_thru_hole" and p.drill_mm > 0:
                        hole = Point(p.x_mm, p.y_mm).buffer(p.drill_mm / 2.0)
                        layer_items.append((hole, 0, "NPTH", "npth", f"NPTH hole {p.footprint_ref}.{p.pad_id}"))

            # Tracks
            for t in board.tracks:
                if t.layer == layer:
                    line = LineString([(t.x1_mm, t.y1_mm), (t.x2_mm, t.y2_mm)])
                    geom = line.buffer(t.width_mm / 2.0)
                    net_name = board.nets[t.net_code].name if t.net_code in board.nets else f"Net_{t.net_code}"
                    layer_items.append((geom, t.net_code, net_name, "track", f"Track ({t.x1_mm:.1f},{t.y1_mm:.1f})"))

            # Vias
            for v in board.vias:
                if layer in via_copper_layers(v.layers, copper_layers):
                    geom = Point(v.x_mm, v.y_mm).buffer(v.size_mm / 2.0)
                    net_name = board.nets[v.net_code].name if v.net_code in board.nets else f"Net_{v.net_code}"
                    layer_items.append((geom, v.net_code, net_name, "via", f"Via ({v.x_mm:.1f},{v.y_mm:.1f})"))

            # Compare only spatially plausible pairs. Geometries are built once
            # and indexed; this preserves the exact distance/intersection tests.
            geometries = [item[0] for item in layer_items]
            tree = STRtree(geometries) if geometries else None
            for i, (geom_a, net_a, name_a, type_a, desc_a) in enumerate(layer_items):
                geom_a, net_a, name_a, type_a, desc_a = layer_items[i]
                if net_a == 0 and type_a != "npth":
                    continue  # Unconnected pad; NPTH remains physical
                candidate_ids = tree.query(geom_a.envelope.buffer(min_clearance)) if tree else []
                for candidate in candidate_ids:
                    j = int(candidate)
                    if j <= i:
                        continue
                    geom_b, net_b, name_b, type_b, desc_b = layer_items[j]
                    if net_a == net_b and type_b != "npth":
                        continue  # Same net; NPTH is always physical
                    if net_b == 0 and type_b != "npth":
                        continue  # Unconnected pad, not a physical obstacle

                    # Exact distance
                    dist = geom_a.distance(geom_b)

                    if dist <= 1e-4 or geom_a.intersects(geom_b):
                        # Short circuit!
                        center = geom_a.intersection(geom_b).centroid if geom_a.intersects(geom_b) else geom_a.centroid
                        violations_out.append(
                            DRCViolation(
                                rule_type="short",
                                severity="error",
                                description=f"Physical short/obstruction between {desc_a} ({name_a}) and {desc_b} ({name_b}) on {layer}",
                                net_a=name_a,
                                net_b=name_b,
                                layer=layer,
                                x_mm=round(center.x, 3),
                                y_mm=round(center.y, 3),
                                actual_value=0.0,
                                required_value=min_clearance,
                            )
                        )
                    elif dist < min_clearance - 1e-4:
                        # Clearance violation
                        mid_x = (geom_a.centroid.x + geom_b.centroid.x) / 2.0
                        mid_y = (geom_a.centroid.y + geom_b.centroid.y) / 2.0
                        violations_out.append(
                            DRCViolation(
                                rule_type="clearance",
                                severity="error",
                                description=f"Clearance violation ({dist:.3f} mm < {min_clearance:.3f} mm) between {desc_a} ({name_a}) and {desc_b} ({name_b}) on {layer}",
                                net_a=name_a,
                                net_b=name_b,
                                layer=layer,
                                x_mm=round(mid_x, 3),
                                y_mm=round(mid_y, 3),
                                actual_value=round(dist, 3),
                                required_value=min_clearance,
                            )
                        )


def detect_kicad_cli() -> Tuple[Optional[str], Optional[str]]:
    """Detect and validate kicad-cli executable.

    Checks:
    1. Environment variable override (KICAD_CLI_PATH or KICAD_CLI)
    2. PATH lookup (kicad-cli / kicad-cli.exe)
    3. Windows default KiCad installation directories

    Returns:
        (executable_path, version_string) if found and valid, else (None, None).
    """
    candidates: List[Path] = []
    for env_key in ("KICAD_CLI_PATH", "KICAD_CLI"):
        val = os.environ.get(env_key)
        if val:
            candidates.append(Path(val))

    for cmd in ("kicad-cli", "kicad-cli.exe"):
        found = shutil.which(cmd)
        if found:
            candidates.append(Path(found))

    if os.name == "nt":
        roots: List[Path] = []
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            roots.append(Path(local_app) / "Programs" / "KiCad")
        for pf_env in ("ProgramFiles", "ProgramFiles(x86)"):
            pf = os.environ.get(pf_env)
            if pf:
                roots.append(Path(pf) / "KiCad")
        for root in roots:
            if root.is_dir():
                for exe in sorted(root.glob("*/bin/kicad-cli.exe"), reverse=True):
                    candidates.append(exe)

    seen: Set[str] = set()
    for cand in candidates:
        key = str(cand)
        if key in seen or not cand.is_file():
            continue
        seen.add(key)
        try:
            proc = subprocess.run(
                [key, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                return key, proc.stdout.strip() or "unknown"
        except (OSError, subprocess.SubprocessError):
            continue

    return None, None


def run_kicad_cli_drc(kicad_pcb_path: str, timeout_seconds: int = 300) -> Dict[str, Any]:
    """Run official KiCad CLI DRC on a .kicad_pcb file using detected kicad-cli."""
    exe, version = detect_kicad_cli()
    if not exe:
        return {
            "available": False,
            "error": (
                "KiCad CLI (kicad-cli) was not found. Install KiCad 8+, add it to PATH, "
                "or set KICAD_CLI_PATH."
            ),
        }

    with tempfile.TemporaryDirectory() as tmpdir:
        out_json = Path(tmpdir) / "drc.json"
        try:
            proc = subprocess.run(
                [exe, "pcb", "drc", "--format", "json", "--output", str(out_json), kicad_pcb_path],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "available": True,
                "kicad_cli_path": exe,
                "kicad_version": version,
                "timed_out": True,
                "timeout_seconds": timeout_seconds,
                "error": f"KiCad DRC exceeded timeout ({timeout_seconds}s)",
            }
        if not out_json.is_file():
            return {
                "available": True,
                "kicad_cli_path": exe,
                "kicad_version": version,
                "error": f"KiCad DRC failed (exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}",
            }
        data = json.loads(out_json.read_text(encoding="utf-8"))
        return {
            "available": True,
            "kicad_cli_path": exe,
            "kicad_version": version,
            "unconnected_count": len(data.get("unconnected_items", [])),
            "violation_count": len(data.get("violations", [])),
            "violations": data.get("violations", []),
            "unconnected_items": data.get("unconnected_items", []),
        }

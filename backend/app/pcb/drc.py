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
from shapely.affinity import rotate as shapely_rotate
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


def _pad_polygon(pad: Pad) -> Polygon:
    """Build exact Shapely copper polygon for a pad respecting shape and rotation."""
    w = max(pad.width_mm, 1e-4)
    h = max(pad.height_mm, 1e-4)
    shape = (pad.shape or "rect").lower()
    if shape == "circle" or (shape == "oval" and abs(w - h) < 1e-4):
        return Point(pad.x_mm, pad.y_mm).buffer(max(w, h) / 2.0, quad_segs=16)

    poly = box(pad.x_mm - w / 2.0, pad.y_mm - h / 2.0, pad.x_mm + w / 2.0, pad.y_mm + h / 2.0)
    rot = getattr(pad, "angle_deg", getattr(pad, "rotation_deg", 0.0))
    if rot:
        poly = shapely_rotate(poly, -rot, origin=(pad.x_mm, pad.y_mm))
    return poly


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
        """Analyze copper connectivity (pads, tracks, vias, and copper zones) to detect unrouted connections."""
        try:
            from app.pcb.connectivity import analyze_board_connectivity
        except ImportError:
            from backend.app.pcb.connectivity import analyze_board_connectivity

        conn = analyze_board_connectivity(board)
        for item in conn.get("missing_connection_candidates", []):
            unrouted_out.append(
                UnroutedConnection(
                    net_code=item["net_id"],
                    net_name=item["net_name"],
                    from_ref=item["from_ref"],
                    from_pad=item["from_pad"],
                    from_x=item["from_pos"]["x"],
                    from_y=item["from_pos"]["y"],
                    to_ref=item["to_ref"],
                    to_pad=item["to_pad"],
                    to_x=item["to_pos"]["x"],
                    to_y=item["to_pos"]["y"],
                    length_mm=item["distance_mm"],
                )
            )
            violations_out.append(
                DRCViolation(
                    rule_type="unconnected",
                    severity="error",
                    description=f"Net {item['net_name']}: Airwire between unconnected cluster ({item['from_ref']}.{item['from_pad']}) and ({item['to_ref']}.{item['to_pad']})",
                    net_a=item["net_name"],
                    x_mm=round((item["from_pos"]["x"] + item["to_pos"]["x"]) / 2.0, 3),
                    y_mm=round((item["from_pos"]["y"] + item["to_pos"]["y"]) / 2.0, 3),
                    actual_value=item["distance_mm"],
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


def parse_kicad_cli_drc_json(data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize raw `kicad-cli pcb drc --format json` payload into DRCViolation & UnroutedConnection dicts."""
    normalized_violations: List[Dict[str, Any]] = []
    for raw_v in data.get("violations", []) or []:
        v_type = str(raw_v.get("type", "drc_violation")).lower()
        sev = str(raw_v.get("severity", "error")).lower()
        desc = str(raw_v.get("description", v_type))
        items = raw_v.get("items", []) or []
        x_mm = 0.0
        y_mm = 0.0
        net_names: List[str] = []
        layer = None
        if items:
            first_pos = items[0].get("pos") or items[0].get("coordinate") or {}
            x_mm = float(first_pos.get("x", 0.0) or 0.0)
            y_mm = float(first_pos.get("y", 0.0) or 0.0)
            for it in items:
                if it.get("net"):
                    net_names.append(str(it["net"]))
                if not layer and it.get("layer"):
                    layer = str(it["layer"])

        if "short" in v_type or "shorting" in v_type:
            rule_type = "short"
        elif "clearance" in v_type:
            rule_type = "clearance"
        elif "width" in v_type:
            rule_type = "min_width"
        elif "edge" in v_type:
            rule_type = "out_of_bounds"
        elif "via" in v_type or "annular" in v_type or "drill" in v_type:
            rule_type = "via_size"
        else:
            rule_type = v_type

        normalized_violations.append({
            "rule_type": rule_type,
            "kicad_code": v_type,
            "severity": "warning" if sev == "warning" else "error",
            "description": desc,
            "net_a": net_names[0] if len(net_names) >= 1 else None,
            "net_b": net_names[1] if len(net_names) >= 2 else None,
            "layer": layer,
            "x_mm": round(x_mm, 3),
            "y_mm": round(y_mm, 3),
            "source": "kicad-cli",
        })

    normalized_unconnected: List[Dict[str, Any]] = []
    for raw_u in (data.get("unconnected_items") or data.get("unconnected") or []):
        items = raw_u.get("items", []) or []
        p_from = (items[0].get("pos") or items[0].get("coordinate") or {}) if len(items) >= 1 else {}
        p_to = (items[1].get("pos") or items[1].get("coordinate") or {}) if len(items) >= 2 else {}
        desc_a = str(items[0].get("description", "")) if len(items) >= 1 else ""
        desc_b = str(items[1].get("description", "")) if len(items) >= 2 else ""
        net_name = str((items[0].get("net") if items else "") or raw_u.get("net", ""))
        fx, fy = float(p_from.get("x", 0.0) or 0.0), float(p_from.get("y", 0.0) or 0.0)
        tx, ty = float(p_to.get("x", 0.0) or 0.0), float(p_to.get("y", 0.0) or 0.0)
        normalized_unconnected.append({
            "net_name": net_name,
            "from_desc": desc_a,
            "to_desc": desc_b,
            "from_x": round(fx, 3),
            "from_y": round(fy, 3),
            "to_x": round(tx, 3),
            "to_y": round(ty, 3),
            "length_mm": round(math.hypot(tx - fx, ty - fy), 3),
            "source": "kicad-cli",
        })

    return {
        "violation_count": len(normalized_violations),
        "unconnected_count": len(normalized_unconnected),
        "violations": normalized_violations,
        "unconnected_items": normalized_unconnected,
        "schematic_parity_count": len(data.get("schematic_parity", []) or []),
    }


def run_kicad_cli_drc(kicad_pcb_path: str, timeout_seconds: int = 300) -> Dict[str, Any]:
    """Run official KiCad CLI DRC on a .kicad_pcb file using detected kicad-cli."""
    pcb_file = Path(kicad_pcb_path)
    if not pcb_file.is_file():
        return {
            "available": False,
            "error": f"PCB file not found for KiCad DRC: {kicad_pcb_path}",
        }

    exe, version = detect_kicad_cli()
    if not exe:
        return {
            "available": False,
            "error": (
                "KiCad CLI (kicad-cli) was not found. Install KiCad 8+, add it to PATH, "
                "or set KICAD_CLI_PATH."
            ),
            "blocker": "kicad-cli binary missing on host/container.",
        }

    with tempfile.TemporaryDirectory() as tmpdir:
        out_json = Path(tmpdir) / "drc.json"
        cmd = [exe, "pcb", "drc", "--format", "json", "--output", str(out_json)]
        has_sch = pcb_file.with_suffix(".kicad_sch").is_file()
        if has_sch:
            cmd.append("--schematic-parity")
        cmd.append(str(pcb_file))

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=max(5, int(timeout_seconds)),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "available": True,
                "kicad_cli_path": exe,
                "kicad_version": version,
                "timed_out": True,
                "timeout_seconds": timeout_seconds,
                "error": f"KiCad DRC timed out after {timeout_seconds}s.",
            }
        except OSError as exc:
            return {
                "available": True,
                "kicad_cli_path": exe,
                "kicad_version": version,
                "error": f"Failed to execute kicad-cli: {exc}",
            }
        if not out_json.is_file():
            return {
                "available": True,
                "kicad_cli_path": exe,
                "kicad_version": version,
                "exit_code": proc.returncode,
                "stderr": proc.stderr.strip(),
                "error": f"KiCad DRC failed (exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}",
            }
        try:
            data = json.loads(out_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return {
                "available": True,
                "kicad_cli_path": exe,
                "kicad_version": version,
                "exit_code": proc.returncode,
                "stderr": proc.stderr.strip(),
                "error": f"Malformed KiCad DRC JSON output: {exc}",
            }
        parsed = parse_kicad_cli_drc_json(data)
        return {
            "available": True,
            "kicad_cli_path": exe,
            "kicad_version": version,
            "exit_code": proc.returncode,
            "stderr": proc.stderr.strip(),
            "schematic_parity_checked": has_sch,
            "unconnected_count": parsed["unconnected_count"],
            "violation_count": parsed["violation_count"],
            "violations": parsed["violations"],
            "unconnected_items": parsed["unconnected_items"],
            "schematic_parity_count": parsed["schematic_parity_count"],
            "raw_report": data,
        }


def run_unified_drc(board: PCBBoard, kicad_pcb_path: Optional[str] = None) -> Dict[str, Any]:
    """Run geometric DRC and enrich with official kicad-cli DRC when available."""
    geom_report = DRCEngine.check_board(board)
    cli_report: Dict[str, Any] = {"available": False}
    if kicad_pcb_path:
        cli_report = run_kicad_cli_drc(kicad_pcb_path)

    return {
        "geometric_drc": {
            "total_violations": geom_report.total_violations,
            "error_count": geom_report.error_count,
            "warning_count": geom_report.warning_count,
            "unconnected_count": geom_report.unconnected_count,
            "clearance_violation_count": geom_report.clearance_violation_count,
            "short_circuit_count": geom_report.short_circuit_count,
            "rule_violation_count": geom_report.rule_violation_count,
            "completion_percentage": geom_report.completion_percentage,
            "violations": [v.__dict__ for v in geom_report.violations],
            "unrouted_connections": [u.__dict__ for u in geom_report.unrouted_connections],
        },
        "kicad_cli": cli_report,
    }

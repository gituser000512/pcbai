"""
KiCad PCB S-Expression Parser and Board Model.

Handles KiCad 6, 7, 8, 9, 10 PCB formats.
Extracts footprints, pads, nets, tracks, vias, board dimensions, layers, and design rules.
Preserves original board immutability.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# Tokenizer for S-expressions
_TOKEN_RE = re.compile(
    r"""
    \s+                       |  # whitespace
    \(                        |  # open paren
    \)                        |  # close paren
    "(?:[^"\\]|\\.)*"         |  # quoted string (with escapes across lines)
    [^\s()"]+                    # bare atom
""",
    re.VERBOSE | re.DOTALL,
)


def tokenize_sexp(text: str) -> List[str]:
    """Tokenize S-expression text into atomic tokens."""
    pos = 0
    n = len(text)
    tokens = []
    for m in _TOKEN_RE.finditer(text):
        if m.start() != pos:
            # Skip any unparseable character gracefully
            pass
        pos = m.end()
        tok = m.group(0)
        if tok.isspace():
            continue
        tokens.append(tok)
    return tokens


def parse_tokens(tokens: List[str], i: int = 0) -> Tuple[Any, int]:
    """Recursively parse token stream into nested python lists and strings."""
    if i >= len(tokens):
        return None, i
    t = tokens[i]
    if t == "(":
        i += 1
        node = []
        while i < len(tokens) and tokens[i] != ")":
            child, i = parse_tokens(tokens, i)
            if child is not None:
                node.append(child)
        return node, i + 1
    elif t == ")":
        return None, i + 1
    else:
        # Bare atom or quoted string
        if t.startswith('"') and t.endswith('"') and len(t) >= 2:
            val = t[1:-1].replace(r"\"", '"').replace(r"\\", "\\")
            return val, i + 1
        return t, i + 1


def parse_sexp(text: str) -> List[Any]:
    """Parse S-expression string into nested structure."""
    tokens = tokenize_sexp(text)
    tree, _ = parse_tokens(tokens, 0)
    return tree if isinstance(tree, list) else []


# Helper navigation utilities
def get_head(node: Any) -> Optional[str]:
    return node[0] if isinstance(node, list) and node and isinstance(node[0], str) else None


def find_child(node: List[Any], name: str) -> Optional[List[Any]]:
    if not isinstance(node, list):
        return None
    for c in node:
        if isinstance(c, list) and get_head(c) == name:
            return c
    return None


def find_children(node: List[Any], name: str) -> List[List[Any]]:
    if not isinstance(node, list):
        return []
    return [c for c in node if isinstance(c, list) and get_head(c) == name]


# Data Classes for PCB entities
@dataclass
class Pad:
    pad_id: str  # e.g. "1"
    net_code: int
    net_name: str
    pad_type: str  # smd, thru_hole, connect, np_thru_hole
    shape: str  # circle, rect, roundrect, oval
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    drill_mm: float
    layers: List[str] = field(default_factory=list)
    footprint_ref: str = ""
    uuid: str = ""
    rotation_deg: float = 0.0
    custom_copper_polygons: List[List[Tuple[float, float]]] = field(default_factory=list)

    @cached_property
    def custom_copper_geometry(self) -> Any:
        if not self.custom_copper_polygons:
            return None
        from shapely.affinity import rotate
        from shapely.geometry import Polygon, box
        from shapely.ops import unary_union
        from shapely.validation import make_valid

        x, y = self.x_mm, self.y_mm
        hw, hh = self.width_mm / 2.0, self.height_mm / 2.0
        anchor = rotate(box(x - hw, y - hh, x + hw, y + hh), -self.rotation_deg, origin=(x, y))
        return unary_union([anchor, *(make_valid(Polygon(outline)) for outline in self.custom_copper_polygons)])


@dataclass
class Footprint:
    reference: str
    value: str
    library_id: str
    layer: str
    x_mm: float
    y_mm: float
    rotation_deg: float
    pads: List[Pad] = field(default_factory=list)
    uuid: str = ""
    graphics: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class TrackSegment:
    x1_mm: float
    y1_mm: float
    x2_mm: float
    y2_mm: float
    width_mm: float
    layer: str
    net_code: int
    uuid: str = ""
    locked: bool = False

    @property
    def length_mm(self) -> float:
        return math.hypot(self.x2_mm - self.x1_mm, self.y2_mm - self.y1_mm)


@dataclass
class Via:
    x_mm: float
    y_mm: float
    size_mm: float
    drill_mm: float
    layers: List[str]
    net_code: int
    uuid: str = ""
    locked: bool = False
    locked: bool = False


@dataclass
class ZonePolygon:
    layer: str
    points: List[Tuple[float, float]]
    holes: List[List[Tuple[float, float]]] = field(default_factory=list)


@dataclass
class CopperZone:
    zone_id: str
    net_code: int
    net_name: str
    layers: List[str]
    outline: List[Tuple[float, float]] = field(default_factory=list)
    filled_polygons: List[ZonePolygon] = field(default_factory=list)
    clearance_mm: float = 0.0
    min_thickness_mm: float = 0.25
    fill_mode: str = "solid"
    is_filled: bool = False
    pad_connection: str = "thermal"  # thermal, solid, none, thru_hole_only
    thermal_gap_mm: float = 0.5
    thermal_bridge_width_mm: float = 0.5
    priority: int = 0
    is_keepout: bool = False
    keepout_rules: Dict[str, str] = field(default_factory=dict)


@dataclass
class Net:
    code: int
    name: str
    pad_count: int = 0
    track_length_mm: float = 0.0
    via_count: int = 0
    is_power: bool = False
    is_ground: bool = False


@dataclass
class BoardBoundary:
    min_x: float
    max_x: float
    min_y: float
    max_y: float
    width_mm: float
    height_mm: float
    shapes: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class DesignRules:
    clearance_mm: float = 0.2
    trace_width_mm: float = 0.2
    via_dia_mm: float = 0.6
    via_drill_mm: float = 0.3
    net_classes: Dict[str, Dict[str, float]] = field(default_factory=dict)


@dataclass
class PCBBoard:
    filename: str
    raw_sexp: List[Any]
    version: str
    generator: str
    layers: List[Dict[str, str]]
    boundary: BoardBoundary
    nets: Dict[int, Net]
    footprints: List[Footprint]
    tracks: List[TrackSegment]
    vias: List[Via]
    design_rules: DesignRules
    pads: List[Pad] = field(default_factory=list)
    zones: List[CopperZone] = field(default_factory=list)
    version_warning: Optional[str] = None

    @property
    def copper_layers(self) -> List[str]:
        return [l["name"] for l in self.layers if l["type"] == "signal" or l["name"].endswith(".Cu")]

    @property
    def total_track_length_mm(self) -> float:
        return sum(t.length_mm for t in self.tracks)

    @property
    def total_via_count(self) -> int:
        return len(self.vias)

    @property
    def unrouted_net_count(self) -> int:
        routed_nets = {t.net_code for t in self.tracks if t.net_code > 0}
        unrouted = 0
        for code, net in self.nets.items():
            if code > 0 and net.pad_count > 1 and code not in routed_nets:
                unrouted += 1
        return unrouted


class PCBParser:
    """Robust parser for KiCad .kicad_pcb files."""

    @classmethod
    def from_file(cls, path: str | Path) -> PCBBoard:
        path = Path(path)
        text = path.read_text(encoding="utf-8", errors="replace")
        return cls.from_string(text, filename=path.name)

    @classmethod
    def from_string(cls, text: str, filename: str = "board.kicad_pcb") -> PCBBoard:
        raw_sexp = parse_sexp(text)
        if not raw_sexp or get_head(raw_sexp) != "kicad_pcb":
            raise ValueError(f"Invalid KiCad PCB format in {filename}")

        version = ""
        generator = ""
        ver_node = find_child(raw_sexp, "version")
        if ver_node and len(ver_node) > 1:
            version = str(ver_node[1])
        version_warning: Optional[str] = None
        if not version:
            version_warning = "KiCad version header missing; assuming KiCad 6+ S-expression defaults."
        else:
            try:
                ver_int = int(version)
                if ver_int < 20210000:
                    version_warning = (
                        f"Legacy KiCad PCB version ({version}) detected; some KiCad 6+ features/UUIDs may be absent."
                    )
            except ValueError:
                version_warning = f"Unrecognized KiCad PCB version format ({version})."
        gen_node = find_child(raw_sexp, "generator")
        if gen_node and len(gen_node) > 1:
            generator = str(gen_node[1])

        # Layers
        layers = []
        layers_node = find_child(raw_sexp, "layers")
        if layers_node:
            for l_item in layers_node[1:]:
                if isinstance(l_item, list) and len(l_item) >= 3:
                    layers.append({
                        "id": str(l_item[0]),
                        "name": str(l_item[1]).strip('"'),
                        "type": str(l_item[2]) if len(l_item) > 2 else "signal",
                        "alias": str(l_item[3]).strip('"') if len(l_item) > 3 else "",
                    })

        # Nets (supports both legacy top-level `(net 1 "GND")` and modern inline `(net "GND")`)
        nets: Dict[int, Net] = {}
        name_to_code: Dict[str, int] = {}

        def _classify_net(name: str) -> Tuple[bool, bool]:
            name_upper = name.upper()
            is_pwr = any(p in name_upper for p in ["VCC", "VDD", "3V3", "5V", "12V", "+", "POWER", "PWR"])
            is_gnd = any(g in name_upper for g in ["GND", "VSS", "GROUND", "0V"])
            return is_pwr, is_gnd

        def _register_net(name: str, preferred_code: Optional[int] = None) -> int:
            clean_name = str(name).strip('"')
            if not clean_name:
                return 0
            if clean_name in name_to_code:
                return name_to_code[clean_name]
            if preferred_code is not None and preferred_code > 0 and preferred_code not in nets:
                code = preferred_code
            else:
                code = max(nets.keys(), default=0) + 1
            is_pwr, is_gnd = _classify_net(clean_name)
            nets[code] = Net(
                code=code,
                name=clean_name,
                is_power=is_pwr,
                is_ground=is_gnd,
            )
            name_to_code[clean_name] = code
            return code

        def _resolve_net_node(net_sub: List[Any], fallback_name: str = "") -> Tuple[int, str]:
            if len(net_sub) < 2:
                if fallback_name:
                    c = _register_net(fallback_name)
                    return c, fallback_name
                return 0, ""
            arg1 = net_sub[1]
            try:
                code = int(arg1)
                if code == 0:
                    if fallback_name:
                        c = _register_net(fallback_name)
                        return c, fallback_name
                    return 0, ""
                name = str(net_sub[2]).strip('"') if len(net_sub) > 2 else fallback_name
                if code in nets:
                    if not name:
                        name = nets[code].name
                elif name:
                    _register_net(name, preferred_code=code)
                else:
                    # Numeric net reference without name
                    nets[code] = Net(code=code, name=f"NET_{code}", is_power=False, is_ground=False)
                    name = nets[code].name
                return code, name
            except (ValueError, TypeError):
                name = str(arg1).strip('"') or fallback_name
                if not name:
                    return 0, ""
                code = _register_net(name)
                return code, name

        for net_node in find_children(raw_sexp, "net"):
            if len(net_node) >= 3:
                try:
                    code = int(net_node[1])
                    name = str(net_node[2]).strip('"')
                    if code > 0 and name:
                        _register_net(name, preferred_code=code)
                    elif code == 0:
                        is_pwr, is_gnd = _classify_net(name)
                        nets[0] = Net(code=0, name=name, is_power=is_pwr, is_ground=is_gnd)
                except (ValueError, IndexError, TypeError):
                    pass

        # Design Rules / Net Classes
        design_rules = DesignRules()
        for nc in find_children(raw_sexp, "net_class"):
            nc_name = nc[1] if len(nc) > 1 else "Default"
            nc_dict = {}
            for param in nc[2:]:
                if isinstance(param, list) and len(param) >= 2:
                    k, v = param[0], param[1]
                    try:
                        nc_dict[k] = float(v)
                    except (ValueError, TypeError):
                        pass
            is_default_nc = str(nc_name).lower() == "default" or not design_rules.net_classes
            if is_default_nc:
                if "clearance" in nc_dict:
                    design_rules.clearance_mm = nc_dict["clearance"]
                if "trace_width" in nc_dict:
                    design_rules.trace_width_mm = nc_dict["trace_width"]
                if "via_dia" in nc_dict:
                    design_rules.via_dia_mm = nc_dict["via_dia"]
                if "via_drill" in nc_dict:
                    design_rules.via_drill_mm = nc_dict["via_drill"]
            design_rules.net_classes[str(nc_name)] = nc_dict

        # Footprints & Pads
        footprints: List[Footprint] = []
        all_pads: List[Pad] = []

        # KiCad footprints: "footprint" in KiCad 6+, "module" in KiCad 5
        fp_nodes = find_children(raw_sexp, "footprint") + find_children(raw_sexp, "module")
        for fp in fp_nodes:
            lib_id = str(fp[1]).strip('"') if len(fp) > 1 else ""
            fp_ref = ""
            fp_val = ""
            fp_layer = "F.Cu"
            fp_x = 0.0
            fp_y = 0.0
            fp_rot = 0.0
            fp_uuid = ""

            for elem in fp[1:]:
                if not isinstance(elem, list) or len(elem) < 2:
                    continue
                k = elem[0]
                if k == "at":
                    try:
                        fp_x = float(elem[1])
                        fp_y = float(elem[2])
                        if len(elem) > 3:
                            fp_rot = float(elem[3])
                    except (ValueError, IndexError):
                        pass
                elif k == "layer":
                    fp_layer = str(elem[1]).strip('"')
                elif k in ("uuid", "tstamp"):
                    fp_uuid = str(elem[1]).strip('"')
                elif k in ("property", "fp_text"):
                    if len(elem) >= 3:
                        prop_name = str(elem[1]).strip('"').lower()
                        prop_val = str(elem[2]).strip('"')
                        if prop_name == "reference":
                            fp_ref = prop_val
                        elif prop_name == "value":
                            fp_val = prop_val

            current_fp = Footprint(
                reference=fp_ref,
                value=fp_val,
                library_id=lib_id,
                layer=fp_layer,
                x_mm=fp_x,
                y_mm=fp_y,
                rotation_deg=fp_rot,
                uuid=fp_uuid,
            )

            # Extract pads inside footprint
            for pad_node in find_children(fp, "pad"):
                pad_id = str(pad_node[1]).strip('"') if len(pad_node) > 1 else "1"
                pad_type = str(pad_node[2]).strip('"') if len(pad_node) > 2 else "smd"
                pad_shape = str(pad_node[3]).strip('"') if len(pad_node) > 3 else "rect"
                pad_rel_x, pad_rel_y, pad_rel_rot = 0.0, 0.0, fp_rot
                pad_w, pad_h = 1.0, 1.0
                drill = 0.0
                pad_layers = []
                pad_net_code = 0
                pad_net_name = ""
                pad_uuid = ""

                for p_sub in pad_node[4:]:
                    if not isinstance(p_sub, list) or len(p_sub) < 1:
                        continue
                    pk = p_sub[0]
                    if pk == "at" and len(p_sub) >= 3:
                        try:
                            pad_rel_x = float(p_sub[1])
                            pad_rel_y = float(p_sub[2])
                            if len(p_sub) > 3:
                                pad_rel_rot = float(p_sub[3])
                        except (ValueError, IndexError):
                            pass
                    elif pk == "size" and len(p_sub) >= 3:
                        try:
                            pad_w = float(p_sub[1])
                            pad_h = float(p_sub[2])
                        except (ValueError, IndexError):
                            pass
                    elif pk == "drill" and len(p_sub) >= 2:
                        for d_tok in p_sub[1:]:
                            if isinstance(d_tok, list):
                                if len(d_tok) >= 3 and d_tok[0] == "offset":
                                    try:
                                        ox, oy = float(d_tok[1]), float(d_tok[2])
                                        pad_r = math.radians(-pad_rel_rot)
                                        pad_rel_x += ox * math.cos(pad_r) - oy * math.sin(pad_r)
                                        pad_rel_y += ox * math.sin(pad_r) + oy * math.cos(pad_r)
                                    except (ValueError, TypeError):
                                        pass
                                continue
                            if str(d_tok).lower() == "oval":
                                continue
                            try:
                                drill = float(d_tok)
                                break
                            except (ValueError, TypeError):
                                continue
                    elif pk == "layers":
                        pad_layers = [str(l).strip('"') for l in p_sub[1:]]
                    elif pk == "net" and len(p_sub) >= 2:
                        pad_net_code, pad_net_name = _resolve_net_node(p_sub)
                    elif pk in ("uuid", "tstamp") and len(p_sub) >= 2:
                        pad_uuid = str(p_sub[1]).strip('"')

                # Calculate absolute pad position taking footprint rotation into account
                # KiCad Y-down coordinate system: positive rotation is CCW
                rad = math.radians(-fp_rot)
                abs_x = fp_x + pad_rel_x * math.cos(rad) - pad_rel_y * math.sin(rad)
                abs_y = fp_y + pad_rel_x * math.sin(rad) + pad_rel_y * math.cos(rad)
                custom_copper_polygons = []
                if pad_shape == "custom":
                    angle = math.radians(-pad_rel_rot)
                    cos_a, sin_a = math.cos(angle), math.sin(angle)
                    for primitives in find_children(pad_node, "primitives"):
                        for polygon in find_children(primitives, "gr_poly"):
                            for points in find_children(polygon, "pts"):
                                outline = []
                                for point in find_children(points, "xy"):
                                    try:
                                        x, y = float(point[1]), float(point[2])
                                    except (IndexError, ValueError, TypeError):
                                        continue
                                    outline.append((abs_x + x * cos_a - y * sin_a, abs_y + x * sin_a + y * cos_a))
                                if len(outline) >= 3:
                                    custom_copper_polygons.append(outline)

                # Link net name if missing
                if pad_net_code in nets and not pad_net_name:
                    pad_net_name = nets[pad_net_code].name

                pad_obj = Pad(
                    pad_id=pad_id,
                    net_code=pad_net_code,
                    net_name=pad_net_name,
                    pad_type=pad_type,
                    shape=pad_shape,
                    x_mm=round(abs_x, 4),
                    y_mm=round(abs_y, 4),
                    width_mm=pad_w,
                    height_mm=pad_h,
                    drill_mm=drill,
                    layers=pad_layers if pad_layers else [fp_layer],
                    footprint_ref=fp_ref,
                    uuid=pad_uuid,
                    rotation_deg=pad_rel_rot,
                    custom_copper_polygons=custom_copper_polygons,
                )
                current_fp.pads.append(pad_obj)
                all_pads.append(pad_obj)

                # Update net pad count
                if pad_net_code in nets:
                    nets[pad_net_code].pad_count += 1

            footprints.append(current_fp)

        # Tracks (segment)
        tracks: List[TrackSegment] = []
        for seg in find_children(raw_sexp, "segment"):
            sx, sy, ex, ey, w, layer, net_code, t_uuid, t_locked = 0.0, 0.0, 0.0, 0.0, 0.2, "F.Cu", 0, "", False
            for s_sub in seg[1:]:
                if not isinstance(s_sub, list) or len(s_sub) < 1:
                    continue
                sk = s_sub[0]
                if sk == "start" and len(s_sub) >= 3:
                    try:
                        sx, sy = float(s_sub[1]), float(s_sub[2])
                    except (ValueError, IndexError):
                        pass
                elif sk == "end" and len(s_sub) >= 3:
                    try:
                        ex, ey = float(s_sub[1]), float(s_sub[2])
                    except (ValueError, IndexError):
                        pass
                elif sk == "width" and len(s_sub) >= 2:
                    try:
                        w = float(s_sub[1])
                    except (ValueError, IndexError):
                        pass
                elif sk == "layer" and len(s_sub) >= 2:
                    layer = str(s_sub[1]).strip('"')
                elif sk == "net" and len(s_sub) >= 2:
                    net_code, _ = _resolve_net_node(s_sub)
                elif sk in ("uuid", "tstamp") and len(s_sub) >= 2:
                    t_uuid = str(s_sub[1]).strip('"')
                elif sk == "locked":
                    t_locked = len(s_sub) == 1 or str(s_sub[1]).strip('"').lower() in ("yes", "true", "1")

            track_obj = TrackSegment(
                x1_mm=sx,
                y1_mm=sy,
                x2_mm=ex,
                y2_mm=ey,
                width_mm=w,
                layer=layer,
                net_code=net_code,
                uuid=t_uuid,
                locked=t_locked,
            )
            tracks.append(track_obj)
            if net_code in nets:
                nets[net_code].track_length_mm += track_obj.length_mm

        # Vias
        vias: List[Via] = []
        for via in find_children(raw_sexp, "via"):
            vx, vy, v_size, v_drill, v_layers, net_code, v_uuid, v_locked = 0.0, 0.0, 0.6, 0.3, ["F.Cu", "B.Cu"], 0, "", False
            for v_sub in via[1:]:
                if not isinstance(v_sub, list) or len(v_sub) < 1:
                    continue
                vk = v_sub[0]
                if vk == "at" and len(v_sub) >= 3:
                    try:
                        vx, vy = float(v_sub[1]), float(v_sub[2])
                    except (ValueError, IndexError):
                        pass
                elif vk == "size" and len(v_sub) >= 2:
                    try:
                        v_size = float(v_sub[1])
                    except (ValueError, IndexError):
                        pass
                elif vk == "drill" and len(v_sub) >= 2:
                    try:
                        v_drill = float(v_sub[1])
                    except (ValueError, IndexError):
                        pass
                elif vk == "layers":
                    v_layers = [str(l).strip('"') for l in v_sub[1:]]
                elif vk == "net" and len(v_sub) >= 2:
                    net_code, _ = _resolve_net_node(v_sub)
                elif vk in ("uuid", "tstamp") and len(v_sub) >= 2:
                    v_uuid = str(v_sub[1]).strip('"')
                elif vk == "locked":
                    v_locked = len(v_sub) == 1 or str(v_sub[1]).strip('"').lower() in ("yes", "true", "1")

            via_obj = Via(
                x_mm=vx,
                y_mm=vy,
                size_mm=v_size,
                drill_mm=v_drill,
                layers=v_layers,
                net_code=net_code,
                uuid=v_uuid,
                locked=v_locked,
            )
            vias.append(via_obj)
            if net_code in nets:
                nets[net_code].via_count += 1

        # Board Boundary from Edge.Cuts
        edge_coords = []
        edge_shapes = []

        # Find gr_rect, gr_line, gr_arc, gr_poly, gr_circle, gr_curve on Edge.Cuts
        for node in raw_sexp:
            if not isinstance(node, list) or len(node) < 1:
                continue
            head = node[0]
            if head not in ("gr_rect", "gr_line", "gr_arc", "gr_poly", "gr_circle", "gr_curve"):
                continue

            # Check layer
            is_edge = False
            for sub in node[1:]:
                if isinstance(sub, list) and len(sub) >= 2 and sub[0] == "layer":
                    if str(sub[1]).strip('"') == "Edge.Cuts":
                        is_edge = True
                        break
            if not is_edge:
                continue

            # Extract coords
            shape_info = {"type": head}
            for sub in node[1:]:
                if not isinstance(sub, list) or len(sub) < 2:
                    continue
                sk = sub[0]
                if sk in ("start", "end", "mid", "center") and len(sub) >= 3:
                    try:
                        px, py = float(sub[1]), float(sub[2])
                        edge_coords.append((px, py))
                        shape_info[sk] = {"x": px, "y": py}
                    except (ValueError, IndexError):
                        pass
                elif sk == "angle" and len(sub) >= 2:
                    try:
                        shape_info["angle"] = float(sub[1])
                    except (ValueError, IndexError):
                        pass
                elif sk == "pts":
                    parsed_pts = cls._parse_pts(sub)
                    for px, py in parsed_pts:
                        edge_coords.append((px, py))
                    shape_info["pts"] = [{"x": px, "y": py} for px, py in parsed_pts]

            if head == "gr_circle" and "center" in shape_info and "end" in shape_info:
                cx, cy = shape_info["center"]["x"], shape_info["center"]["y"]
                cr = math.hypot(shape_info["end"]["x"] - cx, shape_info["end"]["y"] - cy)
                edge_coords.extend([(cx - cr, cy), (cx + cr, cy), (cx, cy - cr), (cx, cy + cr)])

            edge_shapes.append(shape_info)

        # Also collect Edge.Cuts geometry and footprint graphics inside footprints
        fp_idx = 0
        for node in raw_sexp:
            if not isinstance(node, list) or len(node) < 2 or node[0] != "footprint":
                continue
            target_fp = footprints[fp_idx] if fp_idx < len(footprints) else None
            fp_idx += 1
            fp_x, fp_y, fp_rot = 0.0, 0.0, 0.0
            for sub in node[1:]:
                if isinstance(sub, list) and len(sub) >= 3 and sub[0] == "at":
                    try:
                        fp_x, fp_y = float(sub[1]), float(sub[2])
                        if len(sub) >= 4:
                            fp_rot = float(sub[3])
                    except (ValueError, IndexError):
                        pass
                    break
            rad = math.radians(-fp_rot)
            cos_r, sin_r = math.cos(rad), math.sin(rad)
            for sub in node[1:]:
                if not isinstance(sub, list) or len(sub) < 2:
                    continue
                head = sub[0]
                if head not in ("fp_line", "fp_arc", "fp_rect", "fp_poly", "fp_circle", "fp_curve"):
                    continue
                layer_name = ""
                stroke_w = 0.12
                for s in sub[1:]:
                    if isinstance(s, list) and len(s) >= 2 and s[0] == "layer":
                        layer_name = str(s[1]).strip('"')
                    elif isinstance(s, list) and len(s) >= 2 and s[0] == "stroke":
                        for st in s[1:]:
                            if isinstance(st, list) and len(st) >= 2 and st[0] == "width":
                                try:
                                    stroke_w = float(st[1])
                                except ValueError:
                                    pass
                is_edge = layer_name == "Edge.Cuts"
                shape_info: Dict[str, Any] = {"type": head, "source": "footprint", "layer": layer_name, "width": stroke_w}
                for s in sub[1:]:
                    if not isinstance(s, list) or len(s) < 2:
                        continue
                    sk = s[0]
                    if sk in ("start", "end", "mid", "center") and len(s) >= 3:
                        try:
                            lx, ly = float(s[1]), float(s[2])
                            bx = fp_x + lx * cos_r - ly * sin_r
                            by = fp_y + lx * sin_r + ly * cos_r
                            edge_coords.append((bx, by))
                            shape_info[sk] = {"x": bx, "y": by}
                        except (ValueError, IndexError):
                            pass
                    elif sk == "angle" and len(s) >= 2:
                        try:
                            shape_info["angle"] = float(s[1])
                        except (ValueError, IndexError):
                            pass
                    elif sk == "pts":
                        parsed_pts = cls._parse_pts(s)
                        world_pts = []
                        for lx, ly in parsed_pts:
                            bx = fp_x + lx * cos_r - ly * sin_r
                            by = fp_y + lx * sin_r + ly * cos_r
                            if is_edge:
                                edge_coords.append((bx, by))
                            world_pts.append({"x": bx, "y": by})
                        shape_info["pts"] = world_pts

                if is_edge:
                    if head == "fp_circle" and "center" in shape_info and "end" in shape_info:
                        cx, cy = shape_info["center"]["x"], shape_info["center"]["y"]
                        cr = math.hypot(shape_info["end"]["x"] - cx, shape_info["end"]["y"] - cy)
                        edge_coords.extend([(cx - cr, cy), (cx + cr, cy), (cx, cy - cr), (cx, cy + cr)])
                    edge_shapes.append(shape_info)
                elif target_fp is not None and layer_name in ("F.SilkS", "F.Silkscreen", "B.SilkS", "B.Silkscreen", "F.Fab", "B.Fab", "F.CrtYd", "B.CrtYd"):
                    target_fp.graphics.append(shape_info)

        if edge_coords:
            xs = [p[0] for p in edge_coords]
            ys = [p[1] for p in edge_coords]
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
        elif all_pads:
            # Fallback to pad bounds with margin
            xs = [p.x_mm for p in all_pads]
            ys = [p.y_mm for p in all_pads]
            min_x, max_x = min(xs) - 5.0, max(xs) + 5.0
            min_y, max_y = min(ys) - 5.0, max(ys) + 5.0
        else:
            min_x, max_x, min_y, max_y = 0.0, 100.0, 0.0, 100.0

        boundary = BoardBoundary(
            min_x=round(min_x, 3),
            max_x=round(max_x, 3),
            min_y=round(min_y, 3),
            max_y=round(max_y, 3),
            width_mm=round(max_x - min_x, 3),
            height_mm=round(max_y - min_y, 3),
            shapes=edge_shapes,
        )

        zones = cls._parse_zones(raw_sexp, resolve_net_fn=_resolve_net_node)

        return PCBBoard(
            filename=filename,
            raw_sexp=raw_sexp,
            version=version,
            generator=generator,
            layers=layers,
            boundary=boundary,
            nets=nets,
            footprints=footprints,
            tracks=tracks,
            vias=vias,
            design_rules=design_rules,
            pads=all_pads,
            zones=zones,
            version_warning=version_warning,
        )

    @classmethod
    def _parse_pts(cls, pts_node: Optional[List[Any]]) -> List[Tuple[float, float]]:
        pts: List[Tuple[float, float]] = []
        if not pts_node:
            return pts
        for item in pts_node[1:]:
            if isinstance(item, list) and get_head(item) == "xy" and len(item) >= 3:
                try:
                    pts.append((float(item[1]), float(item[2])))
                except (ValueError, TypeError):
                    pass
        return pts

    @classmethod
    def _parse_zones(cls, raw_sexp: List[Any], resolve_net_fn=None) -> List[CopperZone]:
        zones: List[CopperZone] = []
        for idx, z_node in enumerate(find_children(raw_sexp, "zone")):
            net_name = ""
            net_name_node = find_child(z_node, "net_name")
            if net_name_node and len(net_name_node) > 1:
                net_name = str(net_name_node[1]).strip('"')

            net_code = 0
            net_node = find_child(z_node, "net")
            if resolve_net_fn is not None and net_node:
                net_code, resolved_name = resolve_net_fn(net_node, fallback_name=net_name)
                if resolved_name:
                    net_name = resolved_name
            elif net_node and len(net_node) > 1:
                try:
                    net_code = int(net_node[1])
                except (ValueError, TypeError):
                    pass

            zone_id = f"zone_{idx}"
            id_node = find_child(z_node, "uuid") or find_child(z_node, "tstamp")
            if id_node and len(id_node) > 1:
                zone_id = str(id_node[1])

            z_layers: List[str] = []
            layer_node = find_child(z_node, "layer")
            if layer_node and len(layer_node) > 1:
                z_layers = [str(layer_node[1])]
            else:
                layers_node = find_child(z_node, "layers")
                if layers_node and len(layers_node) > 1:
                    z_layers = [str(l) for l in layers_node[1:] if isinstance(l, str)]

            priority = 0
            prio_node = find_child(z_node, "priority")
            if prio_node and len(prio_node) > 1:
                try:
                    priority = int(prio_node[1])
                except (ValueError, TypeError):
                    pass

            min_thickness_mm = 0.25
            mt_node = find_child(z_node, "min_thickness")
            if mt_node and len(mt_node) > 1:
                try:
                    min_thickness_mm = float(mt_node[1])
                except (ValueError, TypeError):
                    pass

            clearance_mm = 0.0
            pad_connection = "thermal"
            cp_node = find_child(z_node, "connect_pads")
            if cp_node:
                for item in cp_node[1:]:
                    if isinstance(item, str):
                        if item == "yes":
                            pad_connection = "solid"
                        elif item == "no":
                            pad_connection = "none"
                        elif item == "thru_hole_only":
                            pad_connection = "thru_hole_only"
                    elif isinstance(item, list) and get_head(item) == "clearance" and len(item) > 1:
                        try:
                            clearance_mm = float(item[1])
                        except (ValueError, TypeError):
                            pass

            is_filled = False
            fill_mode = "solid"
            thermal_gap_mm = 0.5
            thermal_bridge_width_mm = 0.5
            fill_node = find_child(z_node, "fill")
            if fill_node:
                for item in fill_node[1:]:
                    if isinstance(item, str) and item == "yes":
                        is_filled = True
                    elif isinstance(item, list):
                        head = get_head(item)
                        if head == "mode" and len(item) > 1:
                            fill_mode = str(item[1])
                        elif head == "thermal_gap" and len(item) > 1:
                            try:
                                thermal_gap_mm = float(item[1])
                            except (ValueError, TypeError):
                                pass
                        elif head == "thermal_bridge_width" and len(item) > 1:
                            try:
                                thermal_bridge_width_mm = float(item[1])
                            except (ValueError, TypeError):
                                pass

            keepout_node = find_child(z_node, "keepout")
            is_keepout = keepout_node is not None
            keepout_rules: Dict[str, str] = {}
            if keepout_node:
                for item in keepout_node[1:]:
                    if isinstance(item, list) and len(item) >= 2:
                        keepout_rules[str(item[0])] = str(item[1])

            outline: List[Tuple[float, float]] = []
            poly_node = find_child(z_node, "polygon")
            if poly_node:
                outline = cls._parse_pts(find_child(poly_node, "pts"))

            filled_polygons: List[ZonePolygon] = []
            for fp_node in find_children(z_node, "filled_polygon"):
                fp_layer_node = find_child(fp_node, "layer")
                fp_layer = str(fp_layer_node[1]) if fp_layer_node and len(fp_layer_node) > 1 else (z_layers[0] if z_layers else "")
                pts = cls._parse_pts(find_child(fp_node, "pts"))
                if len(pts) >= 3:
                    filled_polygons.append(ZonePolygon(layer=fp_layer, points=pts))

            if filled_polygons:
                is_filled = True

            zones.append(
                CopperZone(
                    zone_id=zone_id,
                    net_code=net_code,
                    net_name=net_name,
                    layers=z_layers,
                    outline=outline,
                    filled_polygons=filled_polygons,
                    clearance_mm=clearance_mm,
                    min_thickness_mm=min_thickness_mm,
                    fill_mode=fill_mode,
                    is_filled=is_filled,
                    pad_connection=pad_connection,
                    thermal_gap_mm=thermal_gap_mm,
                    thermal_bridge_width_mm=thermal_bridge_width_mm,
                    priority=priority,
                    is_keepout=is_keepout,
                    keepout_rules=keepout_rules,
                )
            )
        return zones


# Compatibility aliases and properties
KiCadPCB = PCBBoard
KiCadPCB.load = classmethod(lambda cls, path: PCBParser.from_file(path))

# Dynamic property shims on existing dataclasses for uniform model access
try:
    from app.pcb.models import Point as _Point
except ImportError:
    try:
        from .models import Point as _Point
    except ImportError:
        @dataclass
        class _Point:
            x: float
            y: float

Pad.number = property(lambda self: self.pad_id)
Pad.net_id = property(lambda self: self.net_code)
Pad.at = property(lambda self: _Point(x=self.x_mm, y=self.y_mm))
Pad.size = property(lambda self: _Point(x=self.width_mm, y=self.height_mm))
Pad.drill = property(lambda self: self.drill_mm)

Footprint.at = property(lambda self: _Point(x=self.x_mm, y=self.y_mm))
Footprint.rotation = property(lambda self: self.rotation_deg)
Footprint.is_locked = property(lambda self: False)

TrackSegment.start = property(lambda self: _Point(x=self.x1_mm, y=self.y1_mm))
TrackSegment.end = property(lambda self: _Point(x=self.x2_mm, y=self.y2_mm))
TrackSegment.width = property(lambda self: self.width_mm)
TrackSegment.net_id = property(lambda self: self.net_code)
TrackSegment.length = property(lambda self: self.length_mm)
TrackSegment.tstamp = property(lambda self: self.uuid)

Via.at = property(lambda self: _Point(x=self.x_mm, y=self.y_mm))
Via.size = property(lambda self: self.size_mm)
Via.drill = property(lambda self: self.drill_mm)
Via.net_id = property(lambda self: self.net_code)
Via.tstamp = property(lambda self: self.uuid)

Net.id = property(lambda self: self.code)
Net.pins = property(lambda self: getattr(self, "_pins", []))

BoardBoundary.width = property(lambda self: self.width_mm)
BoardBoundary.height = property(lambda self: self.height_mm)
BoardBoundary.segments = property(lambda self: self.shapes)

PCBBoard.outline = property(lambda self: self.boundary)
PCBBoard.all_layers = property(lambda self: [l["name"] for l in self.layers])


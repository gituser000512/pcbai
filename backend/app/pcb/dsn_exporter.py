"""
Specctra DSN Exporter.

Converts KiCad PCB board models into Specctra Design (.dsn) format
for external autorouters like Freerouting.
Complies with Specctra Design Language specification.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Tuple

try:
    from backend.app.pcb.parser import PCBBoard, Pad, Footprint, PCBParser
except ImportError:
    from app.pcb.parser import PCBBoard, Pad, Footprint, PCBParser


def mm_to_dsn_units(val_mm: float) -> int:
    """Convert mm to DSN units when (unit um) is set. 1 mm = 1000 um."""
    return int(round(val_mm * 1000.0))


def dsn_quote(name: str) -> str:
    """Specctra token quote."""
    if not name or any(c in ' \t()"{}-' for c in name) or name[0] in "0123456789#":
        clean = name.replace('"', '')
        return f'"{clean}"'
    return name


class DSNExporter:
    """Generates valid Specctra DSN files from PCBBoard models."""

    @classmethod
    def export(cls, board: PCBBoard, output_path: str | Path) -> Path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        lines: List[str] = []
        name = board.filename.replace(".kicad_pcb", "").replace(" ", "_")
        lines.append(f'(pcb {dsn_quote(name)}')
        lines.append('  (parser')
        lines.append('    (string_quote ")')
        lines.append('    (space_in_quoted_tokens on)')
        lines.append('  )')
        lines.append('  (resolution um 10)')
        lines.append('  (unit um)')

        # Structure
        lines.append('  (structure')
        copper_layers = board.copper_layers
        if not copper_layers:
            copper_layers = ["F.Cu", "B.Cu"]

        for idx, layer_name in enumerate(copper_layers):
            lines.append(f'    (layer {layer_name}')
            lines.append('      (type signal)')
            lines.append(f'      (property (index {idx}))')
            lines.append('    )')

        # Boundary from board outline
        b = board.boundary
        min_x_u = mm_to_dsn_units(b.min_x)
        max_x_u = mm_to_dsn_units(b.max_x)
        # Note: Specctra Y is inverted relative to KiCad
        min_y_u = mm_to_dsn_units(-b.max_y)
        max_y_u = mm_to_dsn_units(-b.min_y)

        lines.append('    (boundary')
        lines.append(f'      (rect pcb {min_x_u} {min_y_u} {max_x_u} {max_y_u})')
        lines.append('    )')

        # Default Via definition
        via_dia_um = int(round(board.design_rules.via_dia_mm * 1000.0))
        via_drill_um = int(round(board.design_rules.via_drill_mm * 1000.0))
        via_padstack_name = f'Via[0-1]_{via_dia_um}:{via_drill_um}_um'
        lines.append(f'    (via "{via_padstack_name}")')

        # Global rules
        trace_w_u = mm_to_dsn_units(board.design_rules.trace_width_mm)
        clear_u = mm_to_dsn_units(board.design_rules.clearance_mm)
        lines.append('    (rule')
        lines.append(f'      (width {trace_w_u})')
        lines.append(f'      (clearance {clear_u})')
        lines.append('    )')
        lines.append('  )')

        # Placement
        lines.append('  (placement')
        for fp in board.footprints:
            comp_id = dsn_quote(fp.reference)
            fp_x_u = mm_to_dsn_units(fp.x_mm)
            fp_y_u = mm_to_dsn_units(-fp.y_mm)  # Invert Y
            rot = fp.rotation_deg
            side = "back" if fp.layer.startswith("B.") else "front"
            lines.append(f'    (component {comp_id}')
            lines.append(f'      (place {comp_id} {fp_x_u} {fp_y_u} {side} {rot:.1f})')
            lines.append('    )')
        lines.append('  )')

        # Library: component images and padstacks
        lines.append('  (library')
        padstacks_used: Dict[str, Tuple[float, float, str, float]] = {}

        for fp in board.footprints:
            comp_id = dsn_quote(fp.reference)
            lines.append(f'    (image {comp_id}')
            rad = math.radians(fp.rotation_deg)

            for pad in fp.pads:
                # Relative pad coords in unrotated DSN (Y-up) footprint space
                dx_dsn = pad.x_mm - fp.x_mm
                dy_dsn = -(pad.y_mm - fp.y_mm)
                rel_x = dx_dsn * math.cos(rad) + dy_dsn * math.sin(rad)
                rel_y = -dx_dsn * math.sin(rad) + dy_dsn * math.cos(rad)
                rel_x_u = mm_to_dsn_units(rel_x)
                rel_y_u = mm_to_dsn_units(rel_y)

                ps_name = f'Pad_{int(pad.width_mm*1000)}x{int(pad.height_mm*1000)}_{pad.shape}'
                padstacks_used[ps_name] = (pad.width_mm, pad.height_mm, pad.shape, pad.drill_mm)
                lines.append(f'      (pin "{ps_name}" {dsn_quote(pad.pad_id)} {rel_x_u} {rel_y_u})')

            lines.append('    )')

        # Padstack definitions
        for ps_name, (pw, ph, shape, drill) in padstacks_used.items():
            pw_u = mm_to_dsn_units(pw)
            ph_u = mm_to_dsn_units(ph)
            lines.append(f'    (padstack "{ps_name}"')
            # For thru-hole (drill > 0), shapes are on all copper layers; for SMD, use pad layers or F.Cu
            target_layers = copper_layers if drill > 0.0 else ["F.Cu"]
            for lay in target_layers:
                if shape in ("circle", "round"):
                    dia_u = max(pw_u, ph_u)
                    lines.append(f'      (shape (circle {lay} {dia_u}))')
                else:
                    lines.append(f'      (shape (rect {lay} {-pw_u//2} {-ph_u//2} {pw_u//2} {ph_u//2}))')
            lines.append('    )')

        # Via padstack
        via_dia_u = mm_to_dsn_units(board.design_rules.via_dia_mm)
        lines.append(f'    (padstack "{via_padstack_name}"')
        for lay in copper_layers:
            lines.append(f'      (shape (circle {lay} {via_dia_u}))')
        lines.append('    )')

        lines.append('  )')  # End library

        # Network
        lines.append('  (network')
        routed_net_names: List[str] = []

        for code, net in board.nets.items():
            if code == 0:
                continue
            net_q = dsn_quote(net.name)
            routed_net_names.append(net_q)

            # Find all pins belonging to this net
            net_pads = [p for p in board.pads if p.net_code == code]
            lines.append(f'    (net {net_q}')
            pins_str = " ".join(f'{dsn_quote(p.footprint_ref)}-{dsn_quote(p.pad_id)}' for p in net_pads)
            lines.append(f'      (pins {pins_str})')
            lines.append('    )')

        # Default class for all nets
        lines.append(f'    (class kicad_default {" ".join(routed_net_names)}')
        lines.append('      (circuit')
        lines.append(f'        (use_via "{via_padstack_name}")')
        lines.append('      )')
        lines.append('      (rule')
        lines.append(f'        (width {trace_w_u})')
        lines.append(f'        (clearance {clear_u})')
        lines.append('      )')
        lines.append('    )')
        lines.append('  )')  # End network

        # Wiring (empty or existing routes)
        lines.append('  (wiring')
        lines.append('  )')
        lines.append(')')  # End pcb

        content = "\n".join(lines) + "\n"
        out.write_text(content, encoding="utf-8")
        return out


def export_specctra_dsn(board: PCBBoard, output_path: str | Path) -> Path:
    return DSNExporter.export(board, output_path)


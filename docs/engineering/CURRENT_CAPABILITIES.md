# PCBai Current Capabilities

**Last Updated**: 2026-11-27  
**Verified Against**: `main` (`f52c437`)

## 1. KiCad Parsing & Export
- **`.kicad_pcb` Parser & Writer**: `backend/app/pcb/parser.py`, `backend/app/pcb/writer.py`, `backend/app/pcb/routing/kicad_writer.py`. Parses board outline (`Edge.Cuts`), copper layers, footprints, pads, tracks, vias, nets, and zones; exports valid `.kicad_pcb` files.
- **`.kicad_pro` Parser**: `backend/app/pcb/kicad_pro_parser.py`. Extracts project design settings (`min_track_width`, `min_clearance`, `min_via_diameter`, `min_via_drill`, netclasses).
- **`.kicad_dru` Parser**: `backend/app/pcb/kicad_dru_parser.py`. Parses custom KiCad design-rule files.
- **`.kicad_sch` Ingestion**: `POST /api/pcb/upload-project` accepts `.kicad_sch` and extracts symbol/label summary counts.

## 2. Native Routing Engine
- **Unconditional Native Router**: `backend/app/pcb/routing/router.py`, `pathfinder.py`, `grid.py`, `pad_escape.py`, `cleanup.py`, `validator.py`.
- **No External Router**: FreeRouting is completely removed from active execution paths.
- **Routing Profiles**: Quick, Balanced, and Quality budgets configurable via API and UI.

## 3. Design Rule & Connectivity Validation
- **Full-Board DRC**: `backend/app/pcb/drc.py` (`DRCEngine.check_board`) checks connectivity, geometry rules, clearances, and shorts.
- **Connectivity Engine**: `backend/app/pcb/connectivity.py` computes connected components and unconnected electrical nets.
- **Route Validator**: `backend/app/pcb/routing/validator.py` validates individual routed segments/vias against pads, tracks, vias, and board edges.
- **KiCad CLI Integration**: `detect_kicad_cli()` and `run_kicad_cli_drc()` in `backend/app/pcb/drc.py` (requires `kicad-cli` installed on host).

## 4. Frontend & AI Agent
- **Frontend**: React + TypeScript + Vite (`frontend/src/App.tsx`, `frontend/src/services/api.ts`) with PCB canvas rendering, layer visibility, Quick/Project upload, design-rule configuration, routing progress, before/after comparison, and export.
- **Cooper AI Agent**: `backend/app/agents/cooper.py`, `cooper_agent.py`, `cooper_engine/` with tool registry for board summary, net/component/constraint inspection, DRC, routing, and solution comparison.

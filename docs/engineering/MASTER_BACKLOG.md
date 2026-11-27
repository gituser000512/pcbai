# PCBai Master Engineering Backlog

**Last Updated**: 2026-11-27  
**Baseline Commit**: `f52c437` (`main`, 152/152 backend tests passing, frontend `tsc -b && vite build` passing)

## Priority Legend
- **P0**: Critical foundation / correctness / safety blocker
- **P1**: High-priority reliability, DRC, or routing completion improvement
- **P2**: Performance, UX, and advanced engineering capability

---

## P0 — Critical Engineering Foundation

| ID | Title | Status | Dependencies | Acceptance Criteria |
|---|---|---|---|---|
| **ENG-001** | Persist & validate KiCad project uploads (`.kicad_pro`, `.kicad_dru`, `.kicad_sch`) | In Progress | None | `POST /api/pcb/upload-project` validates all file extensions, enforces 100 MB combined limit, persists `BoardSetupConfig` to `StorageService`, and stores `.kicad_pro`/`.kicad_dru` alongside the board. |
| **ENG-002** | Clean up stale FreeRouting references in docstrings, comments, and UI copy | In Progress | None | Zero references to FreeRouting in active API descriptions, Cooper agent tool definitions, or frontend UI copy. Native routing engine is the sole documented & active router. |
| **ENG-003** | Verify effective design-rule precedence & enforcement end-to-end | In Progress | ENG-001 | Regression tests prove `.kicad_pro` / `.kicad_dru` / `BoardSetupConfig` rules (track width, clearance, via diameter/drill, allowed layers, netclasses) alter actual routing behavior; unsupported constraints are explicitly reported. |
| **ENG-004** | Full-board DRC before routing, before export, and after export re-parse | In Progress | None | `DRCEngine.check_board` runs at all 3 checkpoints; violations are compared by identity & geometry (pre-existing vs resolved vs newly introduced); newly routed geometry introducing physical DRC violations is rejected/rolled back while preserving valid partial results. |
| **ENG-005** | Independent KiCad CLI verification harness | In Progress | None | `kicad-cli` availability checked; repeatable validation script prepared; blocker & install instructions documented if `kicad-cli` is absent. |
| **ENG-006** | Establish fresh routing benchmarks on sample boards | Pending | ENG-003, ENG-004 | 3 isolated runs per board/profile (Quick: 20s/2M/200, Balanced: 60s/6M/400, Quality: 120s/12M/800) with full metrics (net completion %, connection attempts, tracks, vias, length, time, memory, expansions, termination reason, DRC). |
| **ENG-007** | Diagnose top 5 routing engine bottlenecks | Pending | ENG-006 | Every failed connection categorized by root cause; top 5 bottlenecks quantified with measured evidence and dependency-ordered optimization plan. |
| **ENG-008** | Live application browser E2E testing | Pending | ENG-001, ENG-004 | Backend + frontend started; Quick Upload, Project Upload, rendering, layer visibility, rule config, native routing, before/after comparison, Cooper AI agent, export, and re-upload verified with screenshots & zero console/500 errors. |

---

## P1 — Routing Engine & Validation Hardening

| ID | Title | Status | Dependencies | Acceptance Criteria |
|---|---|---|---|---|
| **ENG-101** | Enforce `edge_clearance_mm` in native routing grid & validator | Pending | ENG-003, ENG-007 | Board-edge clearance is enforced during pathfinding and `validate_route`, not only in post-route DRC. |
| **ENG-102** | Fine-pitch pad escape & BGA/QFP channel routing improvements | Pending | ENG-007 | Measured improvement in net completion % on dense sample boards (Eurosynth, ZX-Sizif) without DRC regressions. |
| **ENG-103** | Multi-terminal net & Steiner/MST ordering optimization | Pending | ENG-007 | Reduced congestion and rip-up churn on multi-pin power/signal nets. |
| **ENG-104** | Copper-zone / pour connectivity & thermal relief validation | Pending | ENG-004 | Full-board DRC and connectivity engine accurately account for copper zones and pour-to-pad connections. |

---

## P2 — Advanced Capabilities

| ID | Title | Status | Dependencies | Acceptance Criteria |
|---|---|---|---|---|
| **ENG-201** | Differential pair & length-matching constraints | Pending | ENG-101, ENG-102 | Matched-length and coupled-pair routing supported in `BoardSetupConfig` and native router. |
| **ENG-202** | Interactive Cooper AI routing refinement loop | Pending | ENG-008 | Cooper agent iteratively inspects DRC/connectivity deltas and triggers targeted native re-routing. |

# PCBai Product Roadmap

**Last Updated**: 2026-11-27

## Phase 1: P0 Engineering Foundation (Current Cycle)
1. **Repository & Test Baseline**: Clean checkpoint, 100% native routing, 152+ backend tests + frontend production build passing.
2. **KiCad Project Ingestion**: Complete Quick Upload and Project Upload (`.kicad_pcb`, `.kicad_pro`, `.kicad_sch`, `.kicad_dru`) with 100 MB limit, validation, and persisted rule configuration.
3. **Effective Design-Rule Enforcement**: End-to-end verification from upload → parser → `BoardSetupConfig` → native router → validator → export.
4. **Full-Board DRC & Rollback**: 3-point DRC (pre-route, pre-export, post-export re-parse) with violation identity diffing and automatic rollback of violating newly routed geometry.
5. **Independent Verification & Benchmarks**: KiCad CLI verification harness + fresh 3-run benchmarks across Trackball, Eurosynth, USB2Speakon, and ZX-Sizif.
6. **Bottleneck Diagnosis & Live E2E**: Top-5 routing bottlenecks quantified + full browser E2E verification.

## Phase 2: Routing Engine Optimization (Next Cycle)
- Address top-5 bottlenecks identified in Phase 1 (e.g., fine-pitch escape, congestion/rip-up, edge-clearance enforcement, multi-terminal ordering).
- Target >90% electrical net completion on medium-density boards with zero newly introduced DRC violations.

## Phase 3: Advanced PCB Engineering
- Differential pair & length-matching support.
- Copper-zone pour & thermal relief DRC.
- Autonomous Cooper AI iterative routing refinement.

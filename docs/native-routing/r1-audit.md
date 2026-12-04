# PCBai Native Routing Engine — R1 Audit

Base: `581d5dc910f76cd62f2a7d7fe08f422629a56458`  
Branch: `feature/native-routing-optimization`  
Worktree: `C:\Users\Daljeet Singh\Documents\projects\pcbai-routing`

## Result

The isolated worktree was created without modifying `feature/engineering-workspace`. `999cccc` and `177ab96` are engineering/decoupling commits, not native-routing checkpoints. `581d5dc` is the latest native-routing checkpoint and includes the preceding deadline, adaptive-A*, pad-geometry and congestion changes.

## Production flow

`backend/app/api/routes_pcb.py:515` (`route_pcb`) loads the board, builds `RouteConfig` at `:529–567`, selects `run_multi_seed_optimization` at `:635–651` when requested, otherwise calls `route_board` at `:685`. The legacy worker is `backend/app/services/pcb_service.py:158`, calling `execute_pcb_routing` at `:195–200`.

`backend/app/pcb/routing/router.py:82` deep-copies the board, analyzes connectivity (`:95`), builds one `RoutingGrid` (`:111–120`), then routes candidates with direct joins or `find_path` (`:397–433`). `geometry.py:path_to_tracks_and_vias` converts paths; `validator.py:validate_route` checks them. `pad_escape.py:generate_escape_candidates` is the local fallback. Rip-up is `router.py:441–505`; negotiated recovery is `:300–349`, restoring the base occupancy snapshot through `:135–140`. Persistence/post-checks are `routes_pcb.py:_persist_solution` (`:567–619`), writer, reparse, comparator and DRC.

## Capability matrix

| Capability | Evidence | Classification |
|---|---|---|
| A* | `routing/pathfinder.py:find_path` | Partial: bounded deterministic 3-D A*, not globally optimal |
| Grid/adaptive resolution | `routing/grid.py:RoutingGrid`, `from_board` `:316–400` | Partial: uniform run grid plus local fine escape, no global adaptive grid |
| Pad escape | `routing/pad_escape.py:generate_escape_candidates` | Fully integrated bounded fallback |
| Net ordering | `router.py` candidate ordering, `pad_congestion`, `net_order_log` | Partial heuristic |
| Copper protection | `grid.py:from_board` marks pads/tracks/vias/zones | Partial; API says some rules are DRC-only (`routes_pcb.py:416–421`) |
| Congestion | `router.py:pad_congestion`, `history_cost`, `_rank_ripup_nets` | Partial local/history penalties |
| Multi-seed | `routing/multi_seed.py:run_multi_seed_optimization`; API `:635–651` | Implemented, opt-in/profile-dependent |
| Rip-up/reroute | `router.py:441–505`, negotiated `:300–349` | Partial; bounded, split usage/transaction counters |
| Negotiated routing | pass loop, failed corridors, history cost | Partial; not full PathFinder cost model |
| Budget/deadline | `routing/models.py:9–44`; `router.py:89–90` | Fully route-level bounded; phase instrumentation incomplete |
| Differential pair/length matching | `routing/diff_pair.py`, `rule_resolution.py` | Implemented but separate/opt-in |
| Best solution | `router.py:_solution_score`, `multi_seed.py` | Partial; score omits full DRC/length/clearance |
| Connectivity | `pcb/connectivity.py:analyze_board_connectivity` | Fully integrated in result/API |
| DRC | `pcb/drc.py`, `evaluation/drc_engine.py` | Partial; no independent KiCad CLI check |
| Export/persistence | `pcb/writer.py`, `routing/kicad_writer.py`, API persistence | Fully integrated output; independent export validation absent |

## Regression

`backend/tests/test_routing_phase9_1.py::test_negotiated_pass_keeps_ripup_budget_and_reuses_base_grid` passes on `581d5dc`: `ripup_transaction_count == 0`, `grid_rebuild_count == 1`. The monkeypatch defers NET2 while NET1 occupies the corridor; current recovery conditions (`router.py:300–317`) do not require a destructive transaction, and the one-time snapshot at `:120` is restored/re-marked for trials. The reported value 1 is not reproducible on this base. Historical introduction/resolution remains unknown because no bisect was completed. No code or test changed.

## Baseline

The targeted test passed. The Phase 9.1 module reached 100% progress but did not terminate promptly because the trackball fixture is a large route; it was stopped. The full backend suite and a `not trackball` run likewise exceeded the audit window without aggregate results and were stopped. No full-suite pass count is claimed.

Available fixtures: `backend/data/samples/simple_routing_board.kicad_pcb`, `two_net_multiterm_board.kicad_pcb`, `crossover_board.kicad_pcb`, `sample_drc_violation.kicad_pcb`, and the trackball fixture at `test_routing_phase9_1.py:214`; harness: `scripts/benchmark_native_router.py`.

Not instrumented/verified: per-board source hashes, peak memory, phase timings, grid timing, independent KiCad DRC, KiCad export validity, complete multi-board metrics and profiler traces. `RouteResult` (`routing/models.py:62–82`) exposes duration, work, counts, grid rebuilds and rip-up transactions but not the full requested schema.

Verified limitations: uniform grid cost/accuracy tradeoff, expansion-only work accounting, heuristic ordering, bounded rather than global congestion optimization, separate rip-up counters, opt-in diff-pair integration, and reliance on internal rather than independent DRC.

## R2–R9 roadmap

1. **R2 reliability:** normalize budget/transaction accounting; add phase timings, bounded large-board smoke tests and historical regression coverage (`router.py`, `models.py`, `pathfinder.py`).
2. **R3 ordering/congestion:** topology/criticality ordering and global present/history occupancy costs (`connectivity.py`, `router.py`, `pathfinder.py`).
3. **R4 adaptive pathfinding:** coarse-to-fine reusable windows and obstacle masks (`grid.py`, `pad_escape.py`, `pathfinder.py`).
4. **R5 rip-up:** explicit transaction object with victim provenance, rollback and exact committed accounting (`router.py`, `models.py`).
5. **R6 optimization:** score connectivity, DRC, clearance, length, vias and runtime; persist candidates (`alternatives.py`, `multi_seed.py`, API).
6. **R7 electrical constraints:** integrate configured coupled pairs and length groups into the primary plan (`diff_pair.py`, `rule_resolution.py`, `router.py`).
7. **R8 termination/scaling:** stagnation detection, phase telemetry and memory-safe scheduling.
8. **R9 validation/benchmarking:** KiCad CLI checks, source-hashed manifests and multi-board comparison.

Shared dependencies/conflicts: `RouteConfig`, `RouteResult`, parser/connectivity keys, occupancy ownership, rule resolution, DRC semantics, writer persistence and API solution metadata. Recommended first R2 task: instrument and normalize the routing transaction/budget lifecycle, then add timeout-bounded Phase 9.1 and trackball smoke harnesses.

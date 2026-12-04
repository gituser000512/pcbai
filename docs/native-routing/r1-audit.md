# PCBai Native Routing Engine — R1 Audit

Date: 2026-12-03  
Scope: source-code investigation only; no routing implementation or test expectation changes.

## 1. Branch and base verification

The independent worktree is:

`C:\Users\Daljeet Singh\Documents\projects\pcbai-routing`

Branch: `feature/native-routing-optimization`  
Base: `581d5dc910f76cd62f2a7d7fe08f422629a56458` (`Improve native routing search, pad geometry, and congestion recovery`).

`999cccc` and `177ab96` were verified as commits on `feature/engineering-workspace`; they concern engineering rules/decoupling parsing and are not the native-routing checkpoint. `581d5dc` is the newest routing-line checkpoint and contains the preceding native-routing history, including `cbf7ca5` (per-connection deadline), `1dd6b1e` (via-clearance precomputation/full A* budget), `83eee90` and `df3bdab` (adaptive A* limits), and the Phase 9.1 routing tests. The active engineering worktree remained untouched.

## 2. Production execution flow

The primary API entry point is `backend/app/api/routes_pcb.py:515` (`route_pcb`). It builds a `RouteConfig` around lines 529–567, selects multi-seed at lines 635–651 when requested/profile-selected, otherwise calls `route_board` at lines 685–686. The worker-style legacy path is `backend/app/services/pcb_service.py:158` (`_run_routing_worker`), which calls `execute_pcb_routing` at lines 195–200.

The native path is:

1. `route_pcb` loads/parses the board and setup rules.
2. `route_board` (`backend/app/pcb/routing/router.py:82`) deep-copies the board, analyzes connectivity (`:95`), constructs one `RoutingGrid` (`:111–120`), and snapshots base occupancy.
3. Connectivity candidates are selected and ordered in `router.py` (candidate preparation and `net_order_log`), then each pair uses direct joins or `find_path` (`:397–433`).
4. `path_to_tracks_and_vias` converts a path; `validate_route` checks the proposed geometry before commit.
5. Failed routes may use local pad escape (`pad_escape.py:generate_escape_candidates`) or rip-up/retry (`router.py:441–505`), followed by negotiated recovery (`router.py:300–349`) using the base occupancy snapshot and a shallow grid copy.
6. The result is persisted by `routes_pcb.py:_persist_solution` (`:567–619`), written through the PCB writer, reparsed, compared, and checked by DRC.

## 3. Architecture and capability matrix

| Capability | Evidence | Classification |
|---|---|---|
| Native A* | `routing/pathfinder.py:find_path`; 3-D state, Manhattan/turn/via costs, deadline, expansion cap | Partially integrated: deterministic A* is active, but no globally optimal search guarantee |
| Grid | `routing/grid.py:RoutingGrid`, `from_board` around `:316–400` | Partially integrated: uniform resolution per run; no true adaptive global grid |
| Pad escape | `routing/pad_escape.py:generate_escape_candidates` | Fully integrated for local fallback; bounded/fine local grid |
| Net ordering | `router.py` candidate ordering and congestion scoring | Partially integrated: deterministic heuristic, not topology/global-criticality aware |
| Protected copper | `grid.py:from_board`; existing tracks/vias/zones marked | Partially integrated: occupancy protection is present; rule coverage is explicitly not complete in `routes_pcb.py:416–421` |
| Congestion | `router.py:pad_congestion`, `history_cost`, `_rank_ripup_nets` | Partially integrated: local/history penalties, no global negotiated edge-cost model |
| Multi-seed | `routing/multi_seed.py:run_multi_seed_optimization`; API `routes_pcb.py:635–651` | Fully implemented but opt-in/profile-dependent, not default single-run production flow |
| Rip-up/reroute | `router.py:441–505` and negotiated block `:300–349` | Partially integrated; bounded and transactional, but accounting is split between `ripups_used` and `ripup_transaction_count` |
| Negotiated routing | `pathfinder_max_passes`, failed-pair corridors, history cost | Partially integrated; no complete PathFinder-style present/歴 history cost model |
| Budgets/deadlines | `RouteConfig` (`models.py:9–44`), `router.py:89–90`, pathfinder deadline/stats | Fully integrated for route-level work/time; instrumentation is incomplete |
| Differential pair/length matching | `routing/diff_pair.py`; setup resolution in `rule_resolution.py` | Implemented but separate from ordinary `route_board`; integration is partial/opt-in |
| Best solution | `router.py:_solution_score` and saved best tracks/vias; `multi_seed.py` candidate ranking | Partially integrated: score prioritizes connectivity then vias, not full DRC/length/clearance quality |
| Connectivity | `pcb/connectivity.py:analyze_board_connectivity`, refresh calls in router | Fully integrated in native result and API persistence; independent validation should remain separate |
| DRC | `pcb/drc.py`, `evaluation/drc_engine.py`, API post-route checks | Partially integrated: internal DRC runs; independent KiCad CLI DRC is not wired into the route transaction |
| Export/persistence | `pcb/writer.py`, `routing/kicad_writer.py`, `routes_pcb.py:567–619` | Fully integrated for generated `.kicad_pcb`; export validity is not independently certified by KiCad in code |
| Alternatives/cleanup | `routing/alternatives.py`, `cleanup.py`, API autofix | Implemented but auxiliary; not the default `route_board` path |

## 4. Regression investigation

Target: `backend/tests/test_routing_phase9_1.py::test_negotiated_pass_keeps_ripup_budget_and_reuses_base_grid`.

On `581d5dc`, the test passes. Observed expectation: `ripup_transaction_count == 0`; observed result: 0. `grid_rebuild_count == 1` also passes. The test's monkeypatched pathfinder blocks NET2 only while NET1 occupies the corridor. In the current flow, the failed pair is deferred at `router.py:436–439`; negotiated recovery can run only when committed routes and failed pairs meet the recovery conditions at `:300–317`. The base occupancy snapshot is made once at `:120`; recovery restores that snapshot and re-marks generated copper in `grid_without_removed_routes` (`:135–140`), so the test does not require a destructive transaction.

The reported actual value of 1 is not reproducible on the selected base. The likely revision boundary is the routing changes immediately before `581d5dc`, especially the transaction/recovery rewrite in that commit; a historical bisect was not completed in R1. No implementation or test was modified.

## 5. Test and benchmark baseline

Verified:

- The targeted regression passes on the selected base.
- The full `test_routing_phase9_1.py` reached 100% test progress, but the process did not terminate promptly because the trackball fixture test performs a large route; it was stopped and is therefore not reported as a passing module.
- The complete `backend/tests` suite and a `-k 'not trackball'` run were started but did not finish within the audit execution window and were stopped. No aggregate pass/fail count is claimed.

Available fixtures found by source inspection include `backend/data/samples/simple_routing_board.kicad_pcb`, `two_net_multiterm_board.kicad_pcb`, `crossover_board.kicad_pcb`, `sample_drc_violation.kicad_pcb`, and the `sample_boards` trackball fixture referenced by the regression test. The repository also contains `scripts/benchmark_native_router.py`.

The following requested metrics are not currently emitted consistently and are therefore unknown: source hash per benchmark, peak memory, independent KiCad DRC, grid construction/reuse timings, per-phase pathfinding/geometry/congestion timings, committed-vs-attempted rip-up detail, and export validity under KiCad CLI. Existing `RouteResult` exposes duration, work, route counts, grid rebuild count and rip-up transaction count (`routing/models.py:62–82`), but not the full requested benchmark schema.

## 6. Verified limitations and failure causes

- Uniform grid resolution can make large boards expensive and small pad geometry inaccurate; pad escape compensates locally rather than adaptively refining the whole route space.
- Search cost is bounded by a global work budget and deadline, but budget accounting is primarily expansion-based; grid build, Shapely geometry, validation and DRC costs are not included in the same work metric.
- Ordering is heuristic and deterministic, not a global criticality/topology optimizer.
- Rip-up is bounded and protects named nets, but the implementation has separate counters for attempted rip-ups, budget use, and committed transactions, which is a source of accounting ambiguity.
- Differential-pair and length-matching code exists, but ordinary production route invocation does not automatically route every configured pair as a coupled object.
- Internal DRC/connectivity checks do not substitute for independent KiCad validation.

Measured bottlenecks were not successfully profiled in R1 because large-board runs exceeded the practical execution window and no profiler trace was produced. Thus pathfinding, grid construction, Shapely checks, ordering, rip-up and validation are optimization candidates, not verified measured bottlenecks.

## 7. R2–R9 roadmap

### R2 — regression and reliability

Unify route budget accounting and transaction semantics; add phase timings, deterministic timeout tests, historical regression coverage, and a bounded trackball smoke profile. Affected modules: `router.py`, `models.py`, `pathfinder.py`, tests. Acceptance: targeted regression plus full suite completes; identical seed/config yields identical result and accounting.

### R3 — ordering and congestion

Add topology/degree/criticality ordering and global edge occupancy/present-cost history. Affected modules: `connectivity.py`, `router.py`, `pathfinder.py`. Risk: changed route determinism. Acceptance: completion improves on crossing/multiterm fixtures without increased DRC violations.

### R4 — adaptive pathfinding and escape

Introduce coarse-to-fine windows with explicit coordinate transforms and reuseable obstacle masks. Affected modules: `grid.py`, `pad_escape.py`, `pathfinder.py`. Acceptance: equal connectivity/DRC on fixtures with lower expansions and bounded memory.

### R5 — intelligent rip-up/reroute

Make rip-up a transaction object with victim provenance, rollback, and exact committed accounting. Affected modules: `router.py`, `models.py`, grid occupancy tests. Acceptance: zero unnecessary transactions in the Phase 9.1 case and no protected-copper removal.

### R6 — global optimization and candidate selection

Expand scoring to connectivity, DRC, clearance margin, length, vias and runtime; persist comparable candidate metadata. Affected modules: `alternatives.py`, `multi_seed.py`, API persistence. Acceptance: winner is reproducible and never sacrifices connectivity for cosmetic score.

### R7 — electrical constraints

Integrate configured differential pairs and length groups into the primary route plan, with coupled-path validation. Affected modules: `diff_pair.py`, `rule_resolution.py`, `router.py`. Acceptance: configured pair/skew tests pass and ordinary nets remain routable.

### R8 — adaptive termination and scalability

Add stagnation detection, per-board budgets, phase-level telemetry, and memory-safe large-board scheduling. Acceptance: explicit termination reason, no hidden hangs, and benchmark scaling report.

### R9 — independent validation and competitive benchmark

Add KiCad CLI DRC/export checks where available, board/source hashing, repeatable benchmark manifests and multi-board comparison. Acceptance: independent connectivity, DRC and export validity recorded for every benchmark.

## 8. Dependencies, blockers, recommendation

Shared dependencies include parser/model changes, connectivity keys, rule resolution, DRC semantics, writer persistence and API solution metadata. Integration conflicts are most likely around `RouteConfig`, `RouteResult`, occupancy ownership, and board-copy semantics.

Unknowns/blockers: no completed full-suite aggregate, no profiler trace, no independent KiCad CLI result, no stable multi-board benchmark manifest, and no historical revision that reproduces `ripup_transaction_count == 1`.

Recommended first R2 task: instrument and normalize the routing transaction/budget lifecycle in `router.py` and `RouteResult`, then add a fast, timeout-bounded reproduction harness for the Phase 9.1 regression and the trackball smoke case. This creates the evidence needed before algorithmic optimization.

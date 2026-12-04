# R2 Execution Diagnostics

## Verified findings

The Phase 9.1 tests reached 100% progress but the Python/pytest process did not exit promptly. The targeted routing work is synchronous: `backend/app/pcb/routing/router.py:route_board` performs grid construction, A* calls, pad escape, validation and export on the caller thread. No router worker, background thread or async shutdown path exists in this flow. A direct simple-board run completed in 0.490387 s, including 0.031926 s grid construction, 0.318134 s pathfinding, 10 pathfinding calls, 29,691 expanded nodes and 0.106046 s pad escape.

The large Trackball test is therefore an expensive routing workload, but it is not proven to be the sole cause of the non-exiting pytest process. A bounded test run reported all selected tests passed before the process remained alive. The benchmark run also exposed a separate lifecycle issue: KiCad CLI validation could remain active while no result JSON was produced. `scripts/benchmark_native_router.py` used a fixed 300-second subprocess timeout and did not use its new run timeout; R2 changes now pass the configured timeout to KiCad subprocess calls and report native-only mode explicitly.

No evidence was found of a background router thread, rip-up infinite loop, or deadline omission in A*: `route_board` computes one deadline at `router.py:90`, and passes it to every direct A* invocation and pad-escape path. Grid construction and Shapely validation occur outside A* deadline polling, so end-to-end time can exceed the routing deadline on very large boards. This remains a blocker for hard process cancellation.

## Evidence

- Targeted negotiated regression: pass.
- Phase 9.1 excluding Trackball: 12 tests reached pass progress; process did not exit cleanly and was stopped, so this is not reported as a completed pytest run.
- Simple fixture direct route: completed under a 5-second route deadline with telemetry above.
- KiCad CLI was available in the environment, but a benchmark run did not produce a completed report before the child validation lifecycle became the limiting operation.

## Corrected behavior

Telemetry now exposes phase costs and remaining budgets, and benchmark KiCad validation receives the configured per-run timeout instead of a hidden fixed 300-second timeout. Native-only benchmark mode is available when independent KiCad validation is unavailable. Routing limits and electrical constraints were not reduced.

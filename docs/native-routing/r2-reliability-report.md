# R2 Reliability Report

## Changed files and functions

- `backend/app/pcb/routing/models.py:RouteResult`: additive `telemetry` dictionary; existing fields remain unchanged.
- `backend/app/pcb/routing/pathfinder.py:find_path`: records per-call duration in the supplied stats dictionary while preserving expansion/deadline behavior.
- `backend/app/pcb/routing/router.py:route_board`: records grid construction/restoration, connectivity, pathfinding calls/expansions, pad escape, negotiated passes, rip-up attempts/commits/rollbacks, remaining work/time and termination reason. A measured path wrapper covers normal, rip-up and escape-center A* calls.
- `scripts/benchmark_native_router.py:main/check_kicad`: adds native-only operation, Git/environment/seed metadata, telemetry output, explicit KiCad availability/null fields, and passes the configured run timeout to KiCad subprocess validation.
- `backend/tests/test_routing_phase9_1.py`: adds a deterministic telemetry contract test; preserves the existing negotiated-pass regression unchanged.

## Accounting semantics

`ripup_transaction_count` remains backward-compatible and counts attempted rip-up transaction starts. New telemetry distinguishes `ripup_attempts`, `ripup_commits`, and `ripup_rollbacks`; negotiated passes are counted separately. The existing snapshot restoration remains atomic at `router.py:456–468`, and base occupancy is still captured once at `:120`. No original copper is removed by the new instrumentation.

## Budget lifecycle

The route deadline remains one absolute deadline from `router.py:90`; A* receives it on initial, rip-up and escape-center calls. Work is accumulated from A* expansion statistics, including local escape calls. Grid building, connectivity and geometry validation are measured but remain outside the expansion budget, which is an explicit remaining R2 limitation rather than a silently changed limit.

## Acceptance status

Telemetry and targeted behavior: complete. Full backend regression and hard cancellation of all synchronous Python work: incomplete. No routing-quality regression was observed in the targeted tests or simple direct run. R3 congestion algorithms were not implemented.

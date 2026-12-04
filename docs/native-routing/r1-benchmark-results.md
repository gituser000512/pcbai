# PCBai Native Routing — R1 Benchmark Record

Base: `581d5dc910f76cd62f2a7d7fe08f422629a56458`  
Worktree: `C:\Users\Daljeet Singh\Documents\projects\pcbai-routing`

No complete benchmark table is claimed in R1. The available benchmark script is `scripts/benchmark_native_router.py`; fixtures include the four sample boards under `backend/data/samples` and the trackball board referenced by `backend/tests/test_routing_phase9_1.py:214`.

| Item | Result |
|---|---|
| Phase 9.1 negotiated-pass test | PASS; rip-up transactions 0; grid rebuilds 1 |
| Full Phase 9.1 module | Reached 100% progress but did not terminate promptly; stopped |
| Full backend regression | Started, exceeded audit window without aggregate result; stopped |
| `-k not trackball` regression | Started, exceeded audit window without aggregate result; stopped |
| Per-board metrics | Not collected consistently; no fabricated values |
| Independent KiCad DRC | Not available in executed run |
| Peak memory | Not instrumented |
| Source hashes | Not recorded by existing benchmark harness |

The missing fields are instrumentation gaps and execution-window limitations, not zero-valued measurements. R2 should add a manifest-driven benchmark runner with wall-clock timeout, process exit status, source SHA, board counts, connectivity deltas, route length, vias, rip-up counters, grid metrics, memory, native validation, KiCad DRC and export parseability.

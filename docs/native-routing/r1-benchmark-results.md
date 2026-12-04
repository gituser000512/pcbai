# R1 Benchmark Record

Base `581d5dc910f76cd62f2a7d7fe08f422629a56458`; worktree `C:\Users\Daljeet Singh\Documents\projects\pcbai-routing`.

| Run | Result |
|---|---|
| Negotiated-pass regression | PASS; rip-up transactions 0; grid rebuilds 1 |
| Phase 9.1 module | Reached 100% progress, did not terminate promptly; stopped |
| Full backend suite | No aggregate result within audit window; stopped |
| `not trackball` suite | No aggregate result within audit window; stopped |
| Multi-board metrics | Not collected consistently |
| KiCad CLI DRC/export | Not executed |
| Peak memory/source hashes | Not instrumented |

Missing values are instrumentation/execution gaps, not zero measurements. R2 should add a manifest-driven runner with timeout, exit status, source SHA, board counts, connectivity delta, length, vias, rip-up, grid metrics, memory, native validation, KiCad DRC and export parseability.

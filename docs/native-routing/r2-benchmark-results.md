# R2 Benchmark Results

The benchmark runner now records board SHA-256, Git SHA, configuration, seed, environment, route wall time, termination, connectivity, copper digest, native telemetry and nullable KiCad fields. Use `--native-only` when KiCad is unavailable. KiCad subprocess validation uses `--run-timeout`.

| Fixture/run | Before R2 | After R2 | Status |
|---|---|---|---|
| Phase 9.1 negotiated case | rip-up 0, grid rebuilds 1 | unchanged; telemetry added | verified |
| Simple sample, 5 s route budget | no phase metrics | 0.490387 s; grid 0.031926 s; A* 0.318134 s; 29,691 expansions; 10 calls; 4 escapes | verified direct run |
| Trackball | no completed baseline | no completed bounded benchmark | blocker |
| KiCad independent DRC | fixed 300 s child timeout | configured `--run-timeout` passed to child | code verified; fixture run incomplete |

Missing values are null/unknown, never fabricated zeros. A complete multi-board before/after table remains blocked by the non-terminating/long-running fixture execution and benchmark child lifecycle.

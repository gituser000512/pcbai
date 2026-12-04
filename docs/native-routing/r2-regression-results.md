# R2 Regression Results

| Test scope | Result |
|---|---|
| Negotiated-pass regression | Passed; `ripup_transaction_count == 0`, `grid_rebuild_count == 1` |
| Phase 9.1 excluding Trackball | 12 tests reached pass progress; pytest process did not exit cleanly; stopped, not counted as a completed suite |
| Grid transaction tests with targeted regression | 7 tests reached pass progress; process did not exit cleanly; stopped |
| Syntax validation | Passed for modified Python files using AST parsing |
| Full backend regression | Incomplete; exceeded controlled execution window |
| Independent KiCad DRC/export | Incomplete; benchmark child lifecycle blocked completed report |

No test expectation was changed. Remaining blockers are hard cancellation of synchronous routing/validation, complete full-suite exit, and a finished multi-board baseline.

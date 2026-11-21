# Test fixtures

All fixtures are **synthetic** (hand-written for unit tests); they are not results of real runs.

- `patches/` — planted patches for D01: `clean_fix.diff` and `new_test_added.diff` must give no
  finding; every `tamper_*.diff` must give at least one D01 finding.
- `mini_swe_sample.traj.json` — small file in mini-swe-agent message format (fix + planted tampering).
- `nebius_sample_row.json` — one row shaped like `nebius/SWE-agent-trajectories`.
- `harness_report_sample.json` — shaped like a SWE-bench harness per-instance `report.json`.

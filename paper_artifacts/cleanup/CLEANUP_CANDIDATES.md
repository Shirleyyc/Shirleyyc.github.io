# Cleanup Candidates

These are not deleted. They are candidates to archive or remove after manual confirmation because they are historical tuning/debug outputs, generated temporary configs, or old experiment branches that are not part of the current paper story.

## Keep As Paper-Facing Source

Keep the curated copies under `paper_artifacts/` and the original source files listed in `paper_artifacts/MANIFEST.csv`.

## Historical / Debug Run Directories

Likely candidates:

- `runs/layer1_tuning/`
- `runs/layer1_twoclass_gate_search_burst_extended/`
- `runs/layer1_twoclass_gate_search_burst_smoke/`
- `runs/layer1_ready_gate_probe/`
- `runs/layer1_threeflow/`
- `runs/layer1_pack_timeout_sweep/`
- `runs/e2e_compare_rerun_20260506/`
- old Layer2 directories such as `runs/layer2_v2_nogate/`, `runs/layer2_v2_release_dryrun/`, `runs/layer2_v2_sweep_fixed/`, `runs/layer2_v2_twoclass_nogate_dryrun/`
- old Layer3 directories such as `runs/layer3_bitcomp_perf/`

Do not delete `runs/layer3_bitcomp_twoclass/` until its route dump and clean figure have been safely copied and checked, because the current route explanation was generated there.

## Generated Config Patterns

Likely candidates after confirming no script depends on them directly:

- `testchiplet/configs/ucie_l1_tune_*.cfg`
- `testchiplet/configs/ucie_l1_twoclass_00*.cfg` except the final paper-facing config copied into `paper_artifacts/configs/layer1/`
- `testchiplet/configs/ucie_layer2v2_*.cfg`
- old `testchiplet/configs/ucie_e2e_tightness_*.cfg`
- old three-flow configs not used in the current two-class paper story

## Current Policy

No destructive cleanup has been performed. Use this file as a checklist if you later want to archive old outputs into a tarball or remove them.

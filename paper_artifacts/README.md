# Paper Artifacts Index

This directory is the curated, paper-facing subset of the current BookSim2/UCIe experiment workspace. It is intentionally smaller than `runs/`, `testchiplet/configs/`, and `tmpdoc/`.

Nothing was deleted from the original repository. Files here are copied from their source locations so the paper workflow has one clean entry point.

## Paper Story

- **Layer1**: two-class HP/BE end-to-end bound validation. This is the main correctness/tightness case.
- **Layer2**: parameter sensitivity for cross-die boundary effects: PHY/lane bandwidth, packetization, reinjection/release, and strict-priority heterogeneous traffic.
- **Layer3**: architecture-level global bit-complement performance comparison between monolithic 4x4 and 4-chiplet 2x2x2x2 systems, plus route/resource sharing explanation.

## Where To Look

- `layer1/results/`: final Layer1 summary and bound CSV.
- `layer1/figures/`: Qian-style delay record and decomposition.
- `layer2/L2A_lane/`, `L2B_packetization/`, `L2C_reinjection/`, `L2D_priority/`: Layer2 summaries, status files, and figures.
- `layer3/performance/`: Layer3 performance summaries.
- `layer3/route_dump/`: route/resource-sharing CSVs for global bit-complement.
- `configs/`: paper-facing configs/templates/topology files.
- `scripts/`: scripts needed to reproduce the curated experiments.
- `docs/`: current experiment notes and parameter semantics.
- `cleanup/CLEANUP_CANDIDATES.md`: old debug/tuning artifacts that can be archived later after approval.
- `MANIFEST.csv`: exact source path for every copied file.

## Missing Artifacts

- runs/layer1_twoclass_BEunp2/STATUS.md

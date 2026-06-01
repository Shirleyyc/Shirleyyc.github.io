#!/usr/bin/env python3
"""End-to-end harness for paper validation experiments EXP3..EXP9.

EXP1/EXP2 are still driven by the existing run_noc_to_boundary_ablation.py
and run_local_service_tightness.py (covered by run_dac_ucie_validation.py).
This harness focuses on the new experiments and stitches them together with
the analytical bound calculator.

Steps:
  1. Build booksim (unless --skip-build).
  2. Run compute_e2e_bound.py to produce bounds.csv from --params.
  3. Run EXP3..EXP9 in order, each into its own subdir under --out-root.
  4. Render the EXP7 scatter and EXP8 ablation diff plots from generated CSVs.
  5. Write a manifest.csv listing each experiment's output directory.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
from pathlib import Path
from typing import Any

EXPERIMENTS = (
    # Run before any tightness check: validate the paper-wide on-chip ideal
    # assumption. If this fails, downstream bounds are not trustworthy.
    ("preflight_oncchip_ideal", "verify_oncchip_ideal.py"),
    ("exp3_lane_scaling",       "run_lane_scaling_tightness.py"),
    ("exp4_priority_scheduler", "run_priority_scheduler_tightness.py"),
    ("exp5_rx_release",         "run_rx_release_tightness.py"),
    ("exp6_overflow_check",     "run_ready_gate_overflow_check.py"),
    ("exp6_ready_gate",         "run_ready_gate_correctness.py"),
    ("exp7_e2e_tightness",      "run_e2e_tightness.py"),
    ("exp8_model_ablation",     "run_model_ablation.py"),
    ("exp9_sensitivity",        "run_sensitivity_sweep.py"),
    ("exp9_convergence",        "run_tightness_convergence.py"),
)


def run(cmd: list[str], cwd: Path) -> None:
    print("$", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, cwd=cwd, check=True)


def write_manifest(out_root: Path, rows: list[dict[str, str]]) -> None:
    fields = ("experiment", "out_dir", "summary_csv", "figures")
    with (out_root / "manifest.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_full_validation")
    parser.add_argument("--params", default="",
                        help="Optional CSV with per-scenario parameters for compute_e2e_bound.py.")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--only", default="",
                        help="Comma-separated subset of experiment ids "
                             "(e.g. exp3_lane_scaling,exp7_e2e_tightness)")
    parser.add_argument("--bound-csv", default="",
                        help="Pre-computed bounds.csv; if blank, compute_e2e_bound.py is run.")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    scripts = repo / "scripts"
    out_root = Path(args.out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    if not args.skip_build:
        run(["make", "-C", "src", "-j2"], repo)

    bound_csv = Path(args.bound_csv) if args.bound_csv else (out_root / "bounds.csv")
    if not args.bound_csv:
        cmd = ["python3", str(scripts / "compute_e2e_bound.py"),
               "--out", str(bound_csv)]
        if args.params:
            cmd.extend(["--params", args.params])
        run(cmd, repo)

    selected = {x.strip() for x in args.only.split(",") if x.strip()}
    rows: list[dict[str, str]] = []
    for exp_id, script in EXPERIMENTS:
        if selected and exp_id not in selected:
            continue
        out_dir = out_root / exp_id
        cmd = ["python3", str(scripts / script),
               "--repo", str(repo), "--out-root", str(out_dir)]
        if exp_id in {"exp7_e2e_tightness", "exp8_model_ablation",
                      "exp9_sensitivity"} and bound_csv.exists():
            cmd.extend(["--bound-csv", str(bound_csv)])
        run(cmd, repo)

        # Best-effort post-processing visualizations.
        if exp_id == "exp7_e2e_tightness":
            summary = out_dir / "e2e_summary.csv"
            if summary.exists():
                run(["python3", str(scripts / "plot_e2e_tightness_scatter.py"),
                     "--summary", str(summary),
                     "--out", str(out_dir / "fig_exp7_tightness_scatter.svg")], repo)
        if exp_id == "exp8_model_ablation":
            for cand in ("model_ablation_summary.csv", "ablation_summary.csv"):
                p = out_dir / cand
                if p.exists():
                    run(["python3", str(scripts / "plot_ablation_diff.py"),
                         "--summary", str(p),
                         "--out", str(out_dir / "fig_exp8_ablation.svg")], repo)
                    break

        figures = sorted(p.name for p in out_dir.glob("fig_*.svg"))
        summaries = sorted(p.name for p in out_dir.glob("*summary*.csv"))
        rows.append({
            "experiment": exp_id,
            "out_dir": str(out_dir),
            "summary_csv": ";".join(summaries),
            "figures": ";".join(figures),
        })

    write_manifest(out_root, rows)
    print(f"\nManifest: {out_root / 'manifest.csv'}")
    for r in rows:
        print(f"  {r['experiment']:<26s} -> {r['out_dir']}  figs={r['figures']}")


if __name__ == "__main__":
    main()

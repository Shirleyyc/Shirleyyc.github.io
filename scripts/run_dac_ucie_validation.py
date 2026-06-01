#!/usr/bin/env python3
"""One-command DAC UCIe boundary validation harness."""

from __future__ import annotations

import argparse
import csv
import subprocess
from pathlib import Path


EXPERIMENTS = (
    ("l1_boundary_cases", "run_l1_boundary_cases.py", "l1_boundary_cases"),
    ("ready_gate", "run_ready_gate_correctness.py", "ready_gate"),
    ("local_service", "run_local_service_tightness.py", "local_service"),
    ("e2e_tightness", "run_e2e_tightness.py", "e2e_tightness"),
    ("model_ablation", "run_model_ablation.py", "model_ablation"),
    ("convergence", "run_tightness_convergence.py", "convergence"),
)


def run(cmd: list[str], cwd: Path) -> None:
    subprocess.run(cmd, cwd=cwd, check=True)


def write_manifest(out_root: Path, rows: list[dict[str, str]]) -> None:
    with (out_root / "dac_validation_manifest.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=("experiment", "out_dir", "summary", "figures"))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_dac_validation")
    parser.add_argument("--bound-csv", default="")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--only", default="", help="Comma-separated subset: l1_boundary_cases,ready_gate,local_service,e2e_tightness,model_ablation,convergence")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    scripts = repo / "scripts"
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    if not args.skip_build:
        run(["make", "-C", "src", "-j2"], repo)

    wanted = {x.strip() for x in args.only.split(",") if x.strip()}
    rows: list[dict[str, str]] = []
    for name, script, subdir in EXPERIMENTS:
        if wanted and name not in wanted:
            continue
        out_dir = out_root / subdir
        cmd = ["python3", str(scripts / script), "--repo", str(repo), "--out-root", str(out_dir)]
        if args.bound_csv and name in {"local_service", "e2e_tightness", "model_ablation"}:
            cmd.extend(["--bound-csv", args.bound_csv])
        run(cmd, repo)
        figures = sorted(p.name for p in out_dir.glob("fig*.svg"))
        summaries = sorted(p.name for p in out_dir.glob("*summary*.csv"))
        rows.append({
            "experiment": name,
            "out_dir": str(out_dir),
            "summary": ";".join(summaries),
            "figures": ";".join(figures),
        })

    write_manifest(out_root, rows)
    print(f"Wrote {out_root / 'dac_validation_manifest.csv'}")


if __name__ == "__main__":
    main()

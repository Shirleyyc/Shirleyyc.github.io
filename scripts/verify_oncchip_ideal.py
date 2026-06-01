#!/usr/bin/env python3
"""Verify the paper-wide on-chip ideal assumption.

Runs the minimal-load chiplet baseline (ucie_oncchip_ideal_baseline.cfg)
and checks that observed source-side and destination-side per-flow
delays match noc_zero_load_latency() within tolerance. If they don't,
some on-chip stage is being credit-throttled and the analytical bound
results downstream cannot be trusted.

See testchiplet/docs/ON_CHIP_IDEAL_ASSUMPTION.md.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import statistics
import subprocess
import sys
from pathlib import Path

CFG_NAME = "ucie_oncchip_ideal_baseline.cfg"


def _load_bound_module(scripts_dir: Path):
    spec = importlib.util.spec_from_file_location(
        "compute_e2e_bound", scripts_dir / "compute_e2e_bound.py")
    if not spec or not spec.loader:
        raise RuntimeError("cannot load compute_e2e_bound.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def safe_int(v: str, default: int = -1) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def collect_stage(rows: list[dict[str, str]], col: str) -> list[int]:
    return [v for v in (safe_int(r.get(col, ""), -1) for r in rows) if v >= 0]


def run_baseline(booksim: Path, cfg: Path, out_dir: Path, log: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name, f"ucie_trace_dir={out_dir}", "ucie_trace_enable=1"]
    with log.open("w") as fh:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=fh, stderr=subprocess.STDOUT)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_oncchip_ideal_check")
    parser.add_argument("--src-hops", type=int, default=4,
                        help="hops from src router to its boundary (chiplet0: 0->boundary)")
    parser.add_argument("--dest-hops", type=int, default=4,
                        help="hops from dest boundary to dest router")
    parser.add_argument("--routing-delay", type=int, default=1)
    parser.add_argument("--link-delay", type=int, default=1)
    parser.add_argument("--credit-delay", type=int, default=1)
    parser.add_argument("--tolerance-cycles", type=int, default=2,
                        help="absolute cycles slack tolerated above zero-load")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / CFG_NAME
    bound_mod = _load_bound_module(repo / "scripts")

    if not args.no_run:
        run_baseline(booksim, cfg, out_root, out_root / "baseline.log")

    rows = read_rows(out_root / "tagged_flow_trace.csv")
    if not rows:
        print(f"FAIL: no tagged_flow_trace.csv at {out_root}", file=sys.stderr)
        sys.exit(2)

    src_obs = collect_stage(rows, "source_noc_delay")
    dst_obs = collect_stage(rows, "destination_noc_delay")
    if not src_obs or not dst_obs:
        print(f"FAIL: trace columns source_noc_delay / destination_noc_delay missing",
              file=sys.stderr)
        sys.exit(2)

    src_zero = bound_mod.noc_zero_load_latency(args.src_hops, args.routing_delay,
                                               args.link_delay, args.credit_delay)
    dst_zero = bound_mod.noc_zero_load_latency(args.dest_hops, args.routing_delay,
                                               args.link_delay, args.credit_delay)
    src_max = max(src_obs)
    dst_max = max(dst_obs)
    src_mean = statistics.mean(src_obs)
    dst_mean = statistics.mean(dst_obs)

    src_slack = src_max - src_zero
    dst_slack = dst_max - dst_zero
    ok_src = src_slack <= args.tolerance_cycles
    ok_dst = dst_slack <= args.tolerance_cycles

    summary = [
        ("source_noc", args.src_hops, src_zero, src_mean, src_max, src_slack, ok_src),
        ("destination_noc", args.dest_hops, dst_zero, dst_mean, dst_max, dst_slack, ok_dst),
    ]
    print("stage             hops  zero_load  mean_obs  max_obs  slack  verdict")
    for name, hops, z, mean, mx, slack, ok in summary:
        verdict = "PASS" if ok else "FAIL"
        print(f"  {name:<16s} {hops:<5d} {z:<10d} {mean:<9.2f} {mx:<8d} {slack:<6d} {verdict}")

    with (out_root / "oncchip_ideal_summary.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["stage", "hops", "zero_load", "mean_obs", "max_obs", "slack", "verdict"])
        for row in summary:
            w.writerow(list(row[:-1]) + ["PASS" if row[-1] else "FAIL"])

    if not (ok_src and ok_dst):
        print("\nVERDICT: on-chip ideal assumption violated — increase vc_buf_size, "
              "check for interferers on src/dest die, or tighten the experiment scope. "
              "Bounds depending on this assumption are NOT trustworthy until this passes.",
              file=sys.stderr)
        sys.exit(1)
    print("\nVERDICT: on-chip ideal assumption holds within tolerance.")


if __name__ == "__main__":
    main()

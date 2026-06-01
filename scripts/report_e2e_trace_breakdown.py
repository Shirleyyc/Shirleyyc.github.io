#!/usr/bin/env python3
"""Summarize tagged_flow_trace.csv per scenario: delay breakdown max/mean and sanity checks."""

from __future__ import annotations

import argparse
import csv
import statistics
import subprocess
import sys
from pathlib import Path


NUM_COLS = [
    "source_queue_cycles",
    "flit_e2e_cycles",
    "source_noc_delay",
    "injection_queue_cycles",
    "noc_to_boundary_cycles",
    "packetization_delay",
    "scheduler_delay",
    "link_rx_front_delay",
    "rxq_release_delay",
    "destination_noc_delay",
    "end_to_end_delay",
]


def col_stats(rows: list[dict[str, str]], name: str) -> tuple[int, float]:
    vals: list[int] = []
    for r in rows:
        try:
            v = int(r.get(name, ""))
            if v >= 0:
                vals.append(v)
        except ValueError:
            pass
    if not vals:
        return -1, 0.0
    return max(vals), statistics.mean(vals)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "root",
        type=Path,
        help="Directory containing normal/, adversarial_tx/, adversarial_full/ or pass --csv",
    )
    ap.add_argument(
        "--scenarios",
        default="normal,adversarial_tx,adversarial_full",
        help="Comma-separated scenario subdir names",
    )
    ap.add_argument("--verify", action="store_true", help="Run verify_tagged_trace_split.py first")
    args = ap.parse_args()
    root: Path = args.root
    verify_py = Path(__file__).resolve().parent / "verify_tagged_trace_split.py"

    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]

    print("## E2E tagged trace breakdown (max / mean over valid samples)\n")
    header = f"{'scenario':<18}"
    for c in NUM_COLS:
        short = c.replace("_cycles", "").replace("_delay", "")[:18]
        header += f" {short:>14}"
    print(header)
    print("-" * len(header))

    for scen in scenarios:
        csv_path = root / scen / "tagged_flow_trace.csv"
        if not csv_path.exists():
            print(f"{scen:<18} MISSING {csv_path}")
            continue
        if args.verify and verify_py.exists():
            r = subprocess.run(
                [sys.executable, str(verify_py), str(csv_path)],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0:
                print(f"{scen}: verify FAILED\n{r.stdout}\n{r.stderr}", file=sys.stderr)
                return 1
        rows = list(csv.DictReader(csv_path.open(newline="")))
        line = f"{scen:<18}"
        for c in NUM_COLS:
            mx, av = col_stats(rows, c)
            if mx < 0:
                line += f" {'n/a':>14}"
            else:
                line += f" {mx:>6.0f}/{av:>5.0f}"
        print(line)

    print("\nColumns: injection_queue = pre-NoC wait (ctime→head itime); "
          "noc_to_boundary = post-inject to D2D boundary; "
          "source_noc_delay should equal their sum.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

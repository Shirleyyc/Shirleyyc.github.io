#!/usr/bin/env python3
"""
Compare tagged_flow_trace.csv from:
  - mesh16_e2e_compare_adversarial_tx.cfg (4x4 mesh, 16 nodes, no chiplet/UCIe)
  - ucie_e2e_tightness_adversarial_tx.cfg (chipletnet + UCIe)

Run booksim twice first, e.g.:
  cd testchiplet/configs
  ../../src/booksim mesh16_e2e_compare_adversarial_tx.cfg ucie_trace_dir=/tmp/mesh16_cmp
  ../../src/booksim ucie_e2e_tightness_adversarial_tx.cfg ucie_trace_dir=/tmp/chiplet_cmp
  python3 scripts/compare_mesh16_chiplet_tagged.py /tmp/mesh16_cmp/tagged_flow_trace.csv \\
      /tmp/chiplet_cmp/tagged_flow_trace.csv
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from pathlib import Path


def col_stats(rows: list[dict[str, str]], name: str) -> tuple[int, float, int]:
    vals: list[int] = []
    for r in rows:
        try:
            x = int(r.get(name, ""))
            if x >= 0:
                vals.append(x)
        except (ValueError, TypeError):
            pass
    if not vals:
        return -1, 0.0, 0
    return max(vals), statistics.mean(vals), len(vals)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mesh_csv", type=Path)
    ap.add_argument("chiplet_csv", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None, help="Write comparison CSV")
    args = ap.parse_args()
    if not args.mesh_csv.exists() or not args.chiplet_csv.exists():
        print("Missing input CSV(s).", file=sys.stderr)
        return 2

    mesh = list(csv.DictReader(args.mesh_csv.open()))
    chip = list(csv.DictReader(args.chiplet_csv.open()))

    cols = [
        "network_latency_cycles",
        "flit_e2e_cycles",
        "injection_queue_cycles",
        "noc_to_boundary_cycles",
        "destination_noc_delay",
        "end_to_end_delay",
    ]
    print("# Tagged-flow comparison (same injection pattern: burst + bernoulli, bitcomp traffic)\n")

    for label, rows in [("mesh4x4", mesh), ("chipletnet", chip)]:
        print(f"## {label}  n_rows={len(rows)}")
        for c in cols:
            mx, mn, n = col_stats(rows, c)
            suf = ""
            if label == "mesh4x4" and c == "noc_to_boundary_cycles":
                suf = "  (no D2D boundary; column often -1 / ignore)"
            if c == "network_latency_cycles":
                suf += "  <- inject→eject in subnet (pure NoC for mesh; chiplet includes adapters)"
            print(f"  {c}: max={mx}  mean={mn:.2f}{suf}")
        print()

    if args.out:
        hdr = ["case", "n"] + [f"{c}_max" for c in cols] + [f"{c}_mean" for c in cols]
        with args.out.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(hdr)
            for label, rows in [("mesh4x4", mesh), ("chipletnet", chip)]:
                r = [label, len(rows)]
                for c in cols:
                    mx, _, _ = col_stats(rows, c)
                    r.append(mx)
                for c in cols:
                    _, mn, _ = col_stats(rows, c)
                    r.append(round(mn, 4))
                w.writerow(r)
        print(f"Wrote {args.out}")

    print("## Interpretation")
    print("- mesh4x4: `network_latency_cycles` = itime→atime for the only subnet (entire path is NoC).")
    print("- chipletnet: same column sums NoC + UCIe hops in one number; use `noc_to_boundary` +")
    print("  `destination_noc_delay` (+ UCIe middle columns) to decompose.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

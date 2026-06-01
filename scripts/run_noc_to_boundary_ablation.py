#!/usr/bin/env python3
"""
Ablation study for adversarial_tx: how noc_to_boundary / injection_queue / E2E move
when key NoC parameters change. Uses booksim CLI overrides after the base cfg.

Output: prints table + writes ablation_summary.csv under --out-root.
"""

from __future__ import annotations

import argparse
import csv
import statistics
import subprocess
import sys
from pathlib import Path


def col_stats(rows: list[dict[str, str]], name: str) -> tuple[int, float, int]:
    vals: list[int] = []
    for r in rows:
        try:
            v = int(r.get(name, ""))
            if v >= 0:
                vals.append(v)
        except (ValueError, TypeError):
            pass
    if not vals:
        return -1, 0.0, 0
    return max(vals), statistics.mean(vals), len(vals)


def e2e_max(rows: list[dict[str, str]]) -> int:
    m = -1
    for r in rows:
        try:
            v = int(r.get("end_to_end_delay", ""))
            if v >= 0:
                m = max(m, v)
        except ValueError:
            pass
    return m


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument("--out-root", type=Path, default=Path("/tmp/noc_ablation"))
    ap.add_argument(
        "--base-cfg",
        default="ucie_e2e_tightness_adversarial_tx.cfg",
        help="Config under testchiplet/configs/",
    )
    args = ap.parse_args()

    repo: Path = args.repo.resolve()
    booksim = repo / "src" / "booksim"
    cfg_dir = repo / "testchiplet" / "configs"
    cfg_path = cfg_dir / args.base_cfg
    if not booksim.is_file():
        print(f"Missing {booksim}; run make in booksim2/src", file=sys.stderr)
        return 2
    if not cfg_path.is_file():
        print(f"Missing {cfg_path}", file=sys.stderr)
        return 2

    # Raising vc_buf_size alone can burst the D2D TX class buffer; pair with ucie_tx_buffer_size.
    cases: list[tuple[str, list[str]]] = [
        ("baseline", []),
        ("larger_vc_buf", ["vc_buf_size=8", "ucie_tx_buffer_size=96"]),
        ("larger_vc_buf_txbuf", ["vc_buf_size=16", "ucie_tx_buffer_size=128"]),
        ("deeper_tx_only", ["ucie_tx_buffer_size=96"]),
        ("lower_injection", ["injection_rate={0.5,0.22}"]),
        ("prio_BE_tagged", ["class_priority={0,1}"]),
        ("credit_delay_0", ["credit_delay=0"]),
        ("combo_buf_prio", ["vc_buf_size=8", "class_priority={0,1}", "ucie_tx_buffer_size=96"]),
    ]

    args.out_root.mkdir(parents=True, exist_ok=True)
    rows_out: list[dict[str, float | int | str]] = []

    for name, overrides in cases:
        trace_dir = args.out_root / name
        trace_dir.mkdir(parents=True, exist_ok=True)
        cmd = [str(booksim), cfg_path.name, f"ucie_trace_dir={trace_dir}"]
        cmd.extend(overrides)
        log = args.out_root / f"{name}.log"
        with log.open("w") as lf:
            r = subprocess.run(cmd, cwd=cfg_dir, stdout=lf, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            print(f"FAIL {name} exit={r.returncode} log={log}", file=sys.stderr)

        csv_path = trace_dir / "tagged_flow_trace.csv"
        if not csv_path.exists():
            rows_out.append(
                {
                    "case": name,
                    "overrides": ";".join(overrides) or "(none)",
                    "n_rows": 0,
                    "noc_b_max": -1,
                    "noc_b_mean": 0.0,
                    "inj_q_max": -1,
                    "inj_q_mean": 0.0,
                    "e2e_max": -1,
                    "booksim_exit": r.returncode,
                }
            )
            continue

        trows = list(csv.DictReader(csv_path.open(newline="")))
        nb_mx, nb_mn, n = col_stats(trows, "noc_to_boundary_cycles")
        iq_mx, iq_mn, _ = col_stats(trows, "injection_queue_cycles")
        em = e2e_max(trows)
        rows_out.append(
            {
                "case": name,
                "overrides": ";".join(overrides) or "(none)",
                "n_rows": n,
                "noc_b_max": nb_mx,
                "noc_b_mean": round(nb_mn, 2),
                "inj_q_max": iq_mx,
                "inj_q_mean": round(iq_mn, 2),
                "e2e_max": em,
                "booksim_exit": r.returncode,
            }
        )

    summary = args.out_root / "ablation_summary.csv"
    if rows_out:
        fields = list(rows_out[0].keys())
        with summary.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows_out)

    print("## noc_to_boundary ablation (adversarial_tx base)\n")
    print(f"{'case':<22} {'n':>5} {'noc_b_max':>10} {'noc_b_mean':>11} {'inj_q_max':>9} {'e2e_max':>8}  overrides")
    print("-" * 120)
    for row in rows_out:
        print(
            f"{row['case']:<22} {row['n_rows']!s:>5} {row['noc_b_max']!s:>10} {row['noc_b_mean']!s:>11} "
            f"{row['inj_q_max']!s:>9} {row['e2e_max']!s:>8}  {row['overrides']}"
        )
    print(f"\nWrote {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

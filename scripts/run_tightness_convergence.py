#!/usr/bin/env python3
"""Convergence checks for DAC tagged-flow tightness experiments.

The convergence criterion is based on maximum observed tagged-flow delay, not
average latency. Deterministic/adversarial traffic is swept over measurement
horizon; normal/random traffic is swept over seeds.
"""

from __future__ import annotations

import argparse
import csv
import html
import subprocess
from pathlib import Path
from typing import Any


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def safe_int(value: str, default: int = -1) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def safe_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def read_summary(path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    for row in read_rows(path):
        try:
            out[row["metric"]] = float(row["value"])
        except (KeyError, ValueError):
            pass
    return out


def run_case(booksim: Path, cfg: Path, out_dir: Path, log_path: Path,
             overrides: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name, f"ucie_trace_dir={out_dir}", "ucie_trace_enable=1"]
    cmd.extend(f"{k}={v}" for k, v in overrides.items())
    with log_path.open("w") as log:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=log, stderr=subprocess.STDOUT)


def tagged_delay_stats(trace_dir: Path) -> dict[str, Any]:
    by_pid: dict[int, int] = {}
    for row in read_rows(trace_dir / "tagged_flow_trace.csv"):
        pid = safe_int(row.get("pid", ""), -1)
        e2e = safe_int(row.get("end_to_end_delay", ""), -1)
        if e2e < 0:
            e2e = safe_int(row.get("packet_end_to_end_delay", ""), -1)
        if pid >= 0 and e2e >= 0:
            by_pid[pid] = e2e
    summary = read_summary(trace_dir / "summary_metrics.csv")
    return {
        "D_sim_max": max(by_pid.values()) if by_pid else -1,
        "tagged_packet_count": len(by_pid),
        "saturation_indication": int(summary.get("saturation_indication", 0)),
        "trace_dir": str(trace_dir),
    }


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fields: list[str] = []
    for row in rows:
        for key in row.keys():
            if key not in fields:
                fields.append(key)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def txt(x: float, y: float, text: object, size: int = 12,
        anchor: str = "middle", weight: str = "normal") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial, sans-serif" '
        f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
        f'{html.escape(str(text))}</text>'
    )


def line(x1: float, y1: float, x2: float, y2: float,
         color: str = "#333", width: float = 1.0) -> str:
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="{width}"/>'


def write_line_svg(path: Path, title: str, x_label: str, y_label: str,
                   rows: list[dict[str, Any]], x_col: str, y_col: str,
                   color: str) -> None:
    width, height = 760, 420
    x0, x1 = 78, 710
    y0, y1 = 54, 342
    points = [(safe_float(r[x_col]), safe_float(r[y_col], -1.0)) for r in rows if safe_float(r[y_col], -1.0) >= 0]
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    xmin, xmax = min(xs) if xs else 0.0, max(xs) if xs else 1.0
    if xmin == xmax:
        xmax = xmin + 1.0
    ymax = max([1.0] + ys) * 1.12
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        txt(width / 2, 28, title, 16, weight="bold"),
        line(x0, y1, x1, y1, "#222", 1.2),
        line(x0, y0, x0, y1, "#222", 1.2),
    ]
    for frac in (0.25, 0.5, 0.75, 1.0):
        y = y1 - (y1 - y0) * frac
        parts.append(line(x0, y, x1, y, "#ddd", 0.8))
        parts.append(txt(x0 - 8, y + 4, f"{ymax * frac:.0f}", 10, anchor="end"))
    prev = None
    for x, yv in points:
        px = x0 + (x1 - x0) * ((x - xmin) / (xmax - xmin))
        py = y1 - (y1 - y0) * (yv / ymax)
        if prev:
            parts.append(line(prev[0], prev[1], px, py, color, 1.8))
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{color}"/>')
        parts.append(txt(px, y1 + 18, f"{x:g}", 10))
        prev = (px, py)
    parts.append(txt((x0 + x1) / 2, height - 22, x_label, 12))
    parts.append(txt(24, (y0 + y1) / 2, y_label, 12))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def convergence_flags(rows: list[dict[str, Any]], epsilon: float) -> None:
    prev = None
    for row in rows:
        cur = safe_float(row["D_sim_max"], -1.0)
        if prev is None or prev < 0 or cur < 0:
            row["relative_growth_vs_previous"] = ""
            row["converged_vs_previous"] = ""
        else:
            growth = (cur - prev) / max(1.0, prev)
            row["relative_growth_vs_previous"] = growth
            row["converged_vs_previous"] = int(growth <= epsilon)
        prev = cur


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_tightness_convergence")
    parser.add_argument("--horizons", default="1000,2000,4000,8000,16000")
    parser.add_argument("--seeds", default="0,1,2,3,4")
    parser.add_argument("--epsilon", type=float, default=0.02)
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    booksim = repo / "src" / "booksim"
    cfg_dir = repo / "testchiplet" / "configs"
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)

    horizons = [int(x) for x in args.horizons.split(",") if x.strip()]
    seeds = [int(x) for x in args.seeds.split(",") if x.strip()]

    horizon_rows: list[dict[str, Any]] = []
    adv_cfg = cfg_dir / "ucie_e2e_tightness_adversarial_full.cfg"
    for horizon in horizons:
        trace_dir = out_root / f"horizon_{horizon}"
        if not args.no_run:
            run_case(booksim, adv_cfg, trace_dir, out_root / f"horizon_{horizon}.log",
                     {"sample_period": str(horizon), "max_samples": "1", "seed": "0"})
        row = {"sweep": "horizon", "horizon_cycles": horizon, "seed": 0}
        row.update(tagged_delay_stats(trace_dir))
        horizon_rows.append(row)
    convergence_flags(horizon_rows, args.epsilon)

    seed_rows: list[dict[str, Any]] = []
    normal_cfg = cfg_dir / "ucie_e2e_tightness_normal.cfg"
    max_seed_delay = -1
    for seed in seeds:
        trace_dir = out_root / f"seed_{seed}"
        if not args.no_run:
            run_case(booksim, normal_cfg, trace_dir, out_root / f"seed_{seed}.log",
                     {"sample_period": "4000", "max_samples": "1", "seed": str(seed)})
        row = {"sweep": "seed", "horizon_cycles": 4000, "seed": seed}
        row.update(tagged_delay_stats(trace_dir))
        max_seed_delay = max(max_seed_delay, safe_int(str(row["D_sim_max"]), -1))
        row["D_sim_max_global_so_far"] = max_seed_delay
        seed_rows.append(row)

    rows = horizon_rows + seed_rows
    write_csv(out_root / "tightness_convergence_summary.csv", rows)
    write_line_svg(out_root / "fig_horizon_convergence.svg",
                   "Tagged-flow max delay vs measurement horizon",
                   "measurement horizon cycles", "D_sim_max cycles",
                   horizon_rows, "horizon_cycles", "D_sim_max", "#1f77b4")
    write_line_svg(out_root / "fig_seed_sensitivity.svg",
                   "Normal workload seed sensitivity",
                   "seed", "D_sim_max cycles",
                   seed_rows, "seed", "D_sim_max", "#2ca02c")
    print(f"Wrote {out_root / 'tightness_convergence_summary.csv'}")
    print("Figures: fig_horizon_convergence.svg, fig_seed_sensitivity.svg")


if __name__ == "__main__":
    main()

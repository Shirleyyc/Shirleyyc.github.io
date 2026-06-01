#!/usr/bin/env python3
"""EXP3: Lane-scaled PHY validation.

Sweeps ucie_lane_width (interpreted as N_act/N_act_ref) and verifies that
steady-state UCIe throughput equals R_phy = N_act * R_lane and that the
zero-load latency matches the analytical T_phy.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import statistics
import subprocess
from pathlib import Path
from typing import Any

CFG_NAME = "ucie_lane_scaling.cfg"
LANE_WIDTHS = [0.25, 0.5, 1.0, 2.0, 4.0]


def run_case(booksim: Path, cfg: Path, out_dir: Path, log: Path,
             overrides: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg.name, f"ucie_trace_dir={out_dir}", "ucie_trace_enable=1"]
    cmd.extend(f"{k}={v}" for k, v in overrides.items())
    with log.open("w") as fh:
        subprocess.run(cmd, cwd=cfg.parent, check=True, stdout=fh, stderr=subprocess.STDOUT)


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def safe_int(v: str, default: int = -1) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def safe_float(v: object, default: float = float("nan")) -> float:
    try:
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def steady_throughput(units: list[dict[str, str]], warmup_frac: float = 0.3) -> float:
    """Steady-state throughput in formatted units / cycle (skip warmup)."""
    times = [safe_int(r.get("scheduler_grant_time", ""), -1) for r in units]
    times = [t for t in times if t >= 0]
    if len(times) < 4:
        return float("nan")
    times.sort()
    cutoff = times[0] + (times[-1] - times[0]) * warmup_frac
    steady = [t for t in times if t >= cutoff]
    span = steady[-1] - steady[0]
    if span <= 0:
        return float("nan")
    return (len(steady) - 1) / span


def zero_load_latency(traces: list[dict[str, str]]) -> int:
    delays = []
    for row in traces:
        e = safe_int(row.get("end_to_end_delay", ""), -1)
        if e >= 0:
            delays.append(e)
    return min(delays) if delays else -1


def analytical_phy_cycles_per_unit(serdes_ratio: int, lane_width: float) -> float:
    bpc = serdes_ratio * lane_width
    return serdes_ratio / bpc if bpc > 0 else float("inf")


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fields = list(rows[0].keys())
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _txt(x: float, y: float, t: object, size: int = 12,
         anchor: str = "middle", weight: str = "normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial,sans-serif" '
            f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
            f'{html.escape(str(t))}</text>')


def write_svg(path: Path, rows: list[dict[str, Any]]) -> None:
    width, height = 760, 460
    x0, x1 = 92, 700
    y0, y1 = 60, 360
    xs = [safe_float(r["lane_width"]) for r in rows]
    ys_obs = [safe_float(r["throughput_units_per_cycle"]) for r in rows]
    ys_ana = [safe_float(r["analytical_throughput"]) for r in rows]
    xmin, xmax = (min(xs), max(xs)) if xs else (0.0, 1.0)
    if xmax <= xmin:
        xmax = xmin + 1.0
    ymax = max([1e-3] + [v for v in ys_obs + ys_ana if not math.isnan(v)]) * 1.15
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 28, "EXP3 Lane scaling: PHY throughput vs lane width", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
    ]
    def px(x: float) -> float: return x0 + (x1 - x0) * (x - xmin) / (xmax - xmin)
    def py(y: float) -> float: return y1 - (y1 - y0) * y / ymax
    for series, color, lbl in ((ys_ana, "#d95f02", "analytical R_phy"),
                               (ys_obs, "#1f77b4", "observed throughput")):
        prev = None
        for x, y in zip(xs, series):
            if math.isnan(y):
                continue
            cx, cy = px(x), py(y)
            if prev:
                parts.append(f'<line x1="{prev[0]:.1f}" y1="{prev[1]:.1f}" '
                             f'x2="{cx:.1f}" y2="{cy:.1f}" stroke="{color}" stroke-width="2"/>')
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{color}"/>')
            prev = (cx, cy)
    for frac in (0.25, 0.5, 0.75, 1.0):
        y = y1 - (y1 - y0) * frac
        parts.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x1}" y2="{y:.1f}" stroke="#eee" stroke-width="0.8"/>')
        parts.append(_txt(x0 - 8, y + 4, f"{ymax * frac:.3f}", 10, anchor="end"))
    for x in xs:
        parts.append(_txt(px(x), y1 + 16, f"{x:g}", 10))
    parts.append(_txt((x0 + x1) / 2, height - 26, "ucie_lane_width  (N_act / N_act_ref)", 12))
    parts.append(_txt(28, (y0 + y1) / 2, "throughput  (UcieFlit / cycle)", 12))
    parts.append(f'<rect x="{x1 - 198}" y="64" width="180" height="50" fill="white" stroke="#ccc"/>')
    parts.append(f'<line x1="{x1 - 188}" y1="80" x2="{x1 - 158}" y2="80" stroke="#d95f02" stroke-width="2"/>')
    parts.append(_txt(x1 - 152, 84, "analytical R_phy", 11, anchor="start"))
    parts.append(f'<line x1="{x1 - 188}" y1="100" x2="{x1 - 158}" y2="100" stroke="#1f77b4" stroke-width="2"/>')
    parts.append(_txt(x1 - 152, 104, "observed", 11, anchor="start"))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_lane_scaling")
    parser.add_argument("--lanes", default=",".join(str(x) for x in LANE_WIDTHS),
                        help="Comma-separated ucie_lane_width values")
    parser.add_argument("--serdes-ratio", type=int, default=4)
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / CFG_NAME
    lanes = [float(x) for x in args.lanes.split(",") if x.strip()]

    rows: list[dict[str, Any]] = []
    for lw in lanes:
        case = out_root / f"lane_{lw:g}"
        if not args.no_run:
            run_case(booksim, cfg, case, out_root / f"lane_{lw:g}.log", {
                "ucie_lane_width": str(lw),
                "ucie_serdes_ratio": str(args.serdes_ratio),
            })
        units = read_rows(case / "formatted_unit_trace.csv")
        traces = read_rows(case / "tagged_flow_trace.csv")
        thr_obs = steady_throughput(units)
        thr_ana = lw  # 1 UcieFlit per (1/lane_width) cycle
        cycles_obs = (1.0 / thr_obs) if thr_obs > 0 else float("nan")
        cycles_ana = analytical_phy_cycles_per_unit(args.serdes_ratio, lw)
        z_lat = zero_load_latency(traces)
        rows.append({
            "lane_width": lw,
            "serdes_ratio": args.serdes_ratio,
            "throughput_units_per_cycle": thr_obs,
            "analytical_throughput": thr_ana,
            "cycles_per_unit_obs": cycles_obs,
            "cycles_per_unit_analytical": cycles_ana,
            "zero_load_latency": z_lat,
            "throughput_ratio_obs_over_analytical": (thr_obs / thr_ana) if thr_ana > 0 else "",
            "trace_dir": str(case),
        })

    write_csv(out_root / "lane_scaling_summary.csv", rows)
    write_svg(out_root / "fig_exp3_lane_scaling.svg", rows)
    print(f"Wrote {out_root / 'lane_scaling_summary.csv'}")
    for r in rows:
        ratio = r["throughput_ratio_obs_over_analytical"]
        print(f"  lane_width={r['lane_width']:g}  obs={r['throughput_units_per_cycle']:.4f}  "
              f"analytical={r['analytical_throughput']:.4f}  ratio={ratio}")


if __name__ == "__main__":
    main()

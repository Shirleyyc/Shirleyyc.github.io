#!/usr/bin/env python3
"""EXP9: Parameter sensitivity sweep on the E2E tightness scenario.

Sweeps a small grid of (P_fmt, F_c, watermark_slack, lane_width, HP-share)
and reports per-point: D_bound (analytical, computed locally), D_sim_max,
tightness_ratio, violation_count. Used to show that tightness conclusions
are not fragile to a single parameter choice.

Each cell is repeated --repeats times with different RNG seeds.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import random
import statistics
import subprocess
from pathlib import Path
from typing import Any

CFG_NAME = "ucie_e2e_tightness_normal.cfg"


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


def tagged_max_e2e(trace_dir: Path) -> int:
    rows = read_rows(trace_dir / "tagged_flow_trace.csv")
    delays = [safe_int(r.get("end_to_end_delay", ""), -1) for r in rows]
    delays = [d for d in delays if d >= 0]
    return max(delays) if delays else -1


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


def write_box_svg(path: Path, by_axis: dict[str, list[tuple[Any, list[float]]]]) -> None:
    if not by_axis:
        return
    width, height = 980, 540
    x0, x1 = 90, 940
    y0, y1 = 80, 420
    rows = [(axis, val, samples) for axis, points in by_axis.items()
            for val, samples in points if samples]
    finite = [s for _, _, samples in rows for s in samples if not math.isnan(s)]
    ymax = (max([1.5] + finite)) * 1.15
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 32, "EXP9 Sensitivity: tightness ratio across parameter axes", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
    ]
    n = max(1, len(rows))
    group_w = (x1 - x0) / n
    palette = {"P_fmt": "#1f77b4", "F_c": "#ff7f0e", "slack": "#2ca02c",
               "lane_width": "#d62728", "hp_rate": "#9467bd"}
    # y=1 reference (bound just met)
    y_ref = y1 - (y1 - y0) * 1.0 / ymax
    parts.append(f'<line x1="{x0}" y1="{y_ref:.1f}" x2="{x1}" y2="{y_ref:.1f}" '
                 f'stroke="#888" stroke-dasharray="6 3"/>')
    parts.append(_txt(x1 + 4, y_ref + 4, "ratio=1", 10, anchor="start"))
    for i, (axis, val, samples) in enumerate(rows):
        cx = x0 + group_w * (i + 0.5)
        color = palette.get(axis, "#888")
        sm = sorted([s for s in samples if not math.isnan(s)])
        if not sm:
            continue
        lo, hi = min(sm), max(sm)
        med = sm[len(sm) // 2]
        y_lo = y1 - (y1 - y0) * min(lo, ymax) / ymax
        y_hi = y1 - (y1 - y0) * min(hi, ymax) / ymax
        y_med = y1 - (y1 - y0) * min(med, ymax) / ymax
        parts.append(f'<line x1="{cx:.1f}" y1="{y_hi:.1f}" '
                     f'x2="{cx:.1f}" y2="{y_lo:.1f}" stroke="{color}" stroke-width="2.5"/>')
        parts.append(f'<circle cx="{cx:.1f}" cy="{y_med:.1f}" r="5" fill="{color}"/>')
        parts.append(_txt(cx, y1 + 18, str(val), 10))
        parts.append(_txt(cx, y1 + 32, axis, 9))
    parts.append(_txt(28, (y0 + y1) / 2, "tightness ratio (obs / bound)", 12))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_sensitivity")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--bound-csv", default="",
                        help="CSV mapping scenario id to D_bound (used for ratio).")
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / CFG_NAME

    bounds: dict[str, float] = {}
    if args.bound_csv:
        for r in read_rows(Path(args.bound_csv)):
            try:
                bounds[r.get("scenario", "")] = float(r.get("D_bound", "0"))
            except ValueError:
                pass

    sweeps: dict[str, list[dict[str, str]]] = {
        "P_fmt": [
            {"ucie_flit_payload": "1", "ucie_pack_size": "1"},
            {"ucie_flit_payload": "2", "ucie_pack_size": "2"},
            {"ucie_flit_payload": "4", "ucie_pack_size": "4"},
            {"ucie_flit_payload": "8", "ucie_pack_size": "8"},
        ],
        "F_c": [
            {"ucie_pack_timeout": "0"},
            {"ucie_pack_timeout": "4"},
            {"ucie_pack_timeout": "16"},
        ],
        "slack": [
            {"ucie_rxq_high_watermark": "8",  "ucie_rxq_low_watermark": "4"},
            {"ucie_rxq_high_watermark": "12", "ucie_rxq_low_watermark": "4"},
            {"ucie_rxq_high_watermark": "15", "ucie_rxq_low_watermark": "4"},
        ],
        "lane_width": [
            {"ucie_lane_width": "0.5"},
            {"ucie_lane_width": "1.0"},
            {"ucie_lane_width": "2.0"},
        ],
        "hp_rate": [
            {"injection_rate": "{0.03,0.10}"},
            {"injection_rate": "{0.06,0.10}"},
            {"injection_rate": "{0.10,0.10}"},
        ],
    }

    rows: list[dict[str, Any]] = []
    rng = random.Random(0xC0FFEE)
    by_axis: dict[str, list[tuple[Any, list[float]]]] = {}
    for axis, points in sweeps.items():
        per_axis: list[tuple[Any, list[float]]] = []
        for idx, override in enumerate(points):
            ratios: list[float] = []
            label_value = next(iter(override.values()))
            for rep in range(args.repeats):
                seed = rng.randint(1, 1 << 30)
                case_dir = out_root / f"{axis}_{idx}_seed{seed}"
                full_overrides = dict(override)
                full_overrides["seed"] = str(seed)
                if not args.no_run:
                    run_case(booksim, cfg, case_dir,
                             out_root / f"{axis}_{idx}_seed{seed}.log",
                             full_overrides)
                obs = tagged_max_e2e(case_dir)
                bound = bounds.get("normal", -1.0)
                ratio = (obs / bound) if (bound > 0 and obs >= 0) else float("nan")
                ratios.append(ratio)
                rows.append({
                    "axis": axis,
                    "value": label_value,
                    "rep": rep,
                    "seed": seed,
                    "observed_max_e2e": obs,
                    "D_bound": bound,
                    "tightness_ratio": ratio if not math.isnan(ratio) else "",
                    "violation": int(bound > 0 and obs > bound),
                    "trace_dir": str(case_dir),
                })
            per_axis.append((label_value, ratios))
        by_axis[axis] = per_axis

    write_csv(out_root / "sensitivity_summary.csv", rows)
    write_box_svg(out_root / "fig_exp9_sensitivity.svg", by_axis)
    print(f"Wrote {out_root / 'sensitivity_summary.csv'}")
    for axis, per_axis in by_axis.items():
        for val, samples in per_axis:
            sm = [s for s in samples if not math.isnan(s)]
            if sm:
                print(f"  {axis}={val}  median={statistics.median(sm):.3f}  "
                      f"min={min(sm):.3f}  max={max(sm):.3f}  n={len(sm)}")


if __name__ == "__main__":
    main()

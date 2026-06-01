#!/usr/bin/env python3
"""EXP6 enhancement: ready-gate overflow correctness.

The paper requires H + Delta_ov <= C^rx for overflow freedom, where
    Delta_ov = R^open * (T_fb_down + T_pipe) + G.
This sweeps (H, T_fb) configurations on either side of that boundary and
checks:
  (i) under safe configs the simulator never observes RXQ overflow;
  (ii) under unsafe configs RXQ occupancy actually reaches the capacity
       (showing the bound is not loose-on-purpose).

Reuses ucie_ready_gate_correctness.cfg.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import subprocess
from pathlib import Path
from typing import Any

CFG_NAME = "ucie_ready_gate_correctness.cfg"
BE_CLASS = 1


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


def read_summary(path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    if not path.exists():
        return out
    for row in read_rows(path):
        try:
            out[row["metric"]] = float(row["value"])
        except (KeyError, ValueError):
            pass
    return out


def overshoot_bound(R_open: float, T_fb_down: int, T_pipe: int, G: int) -> int:
    return int(math.ceil(R_open * (T_fb_down + T_pipe) + G))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def _txt(x: float, y: float, t: object, size: int = 12,
         anchor: str = "middle", weight: str = "normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial,sans-serif" '
            f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
            f'{html.escape(str(t))}</text>')


def write_svg(path: Path, rows: list[dict[str, Any]]) -> None:
    width, height = 880, 460
    x0, x1 = 110, 820
    y0, y1 = 70, 360
    obs = [safe_float(r["max_overshoot"]) for r in rows]
    ana = [safe_float(r["delta_ov_bound"]) for r in rows]
    cap = [safe_float(r["capacity"]) for r in rows]
    finite = [v for v in obs + ana + cap if not math.isnan(v)]
    ymax = max([1.0] + finite) * 1.18
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 28, "EXP6 Ready-gate overflow boundary check", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
    ]
    n = max(1, len(rows))
    group_w = (x1 - x0) / n
    for i, row in enumerate(rows):
        cx = x0 + group_w * (i + 0.5)
        for off, val, color in (
            (-0.30, safe_float(row["max_overshoot"]), "#1f77b4"),
            ( 0.00, safe_float(row["delta_ov_bound"]), "#d95f02"),
            (+0.30, safe_float(row["max_rxq_occupancy"]), "#2ca02c"),
        ):
            if math.isnan(val):
                continue
            h = (y1 - y0) * min(val, ymax) / ymax
            x = cx + off * group_w * 0.4 - group_w * 0.10
            parts.append(f'<rect x="{x:.1f}" y="{y1 - h:.1f}" '
                         f'width="{group_w * 0.20:.1f}" height="{h:.1f}" fill="{color}"/>')
            parts.append(_txt(x + group_w * 0.10, y1 - h - 4, f"{val:.0f}", 10))
        # capacity reference line per-bar
        cap_v = safe_float(row["capacity"])
        if not math.isnan(cap_v):
            yc = y1 - (y1 - y0) * cap_v / ymax
            parts.append(f'<line x1="{cx - group_w * 0.45}" y1="{yc:.1f}" '
                         f'x2="{cx + group_w * 0.45}" y2="{yc:.1f}" '
                         f'stroke="#888" stroke-dasharray="6 3" stroke-width="1.2"/>')
        parts.append(_txt(cx, y1 + 18, row["case"], 10))
        verdict = "OK" if int(row["safe_config"]) == int(row["overflow_free"]) else "MISMATCH"
        parts.append(_txt(cx, y1 + 32, verdict, 10,
                          weight="bold" if verdict == "MISMATCH" else "normal"))
    parts.append(_txt((x0 + x1) / 2, height - 22, "case (H, feedback delay)", 12))
    parts.append(_txt(28, (y0 + y1) / 2, "UCIe units", 12))
    parts.append(f'<rect x="{x1 - 220}" y="74" width="200" height="74" fill="white" stroke="#ccc"/>')
    for i, (color, lbl) in enumerate((("#1f77b4", "observed overshoot"),
                                      ("#d95f02", "analytical Δ_ov"),
                                      ("#2ca02c", "max RXQ occupancy"))):
        yy = 90 + i * 18
        parts.append(f'<rect x="{x1 - 210}" y="{yy}" width="12" height="12" fill="{color}"/>')
        parts.append(_txt(x1 - 192, yy + 10, lbl, 11, anchor="start"))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/tmp/ucie_overflow_check")
    parser.add_argument("--R-open", type=float, default=1.0,
                        help="open-loop forward rate (UcieFlit/cycle)")
    parser.add_argument("--T-pipe", type=int, default=8,
                        help="residual forward pipeline cycles past the gating point")
    parser.add_argument("--G", type=int, default=1,
                        help="non-preemptive transfer granularity bound")
    parser.add_argument("--capacity", type=int, default=16)
    parser.add_argument("--low", type=int, default=4)
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src" / "booksim"
    cfg = repo / "testchiplet" / "configs" / CFG_NAME

    # (label, H, feedback_delay)
    matrix = [
        ("safe_low_fb",      12,  4),
        ("safe_mid_fb",      10,  8),
        ("safe_tight",        8, 16),
        ("unsafe_high_fb",   14, 16),   # H + Δ_ov > C
        ("unsafe_max_fb",    15, 24),   # H + Δ_ov >> C
    ]

    rows: list[dict[str, Any]] = []
    for label, H, T_fb in matrix:
        case_dir = out_root / label
        if not args.no_run:
            run_case(booksim, cfg, case_dir, out_root / f"{label}.log", {
                "ucie_rx_buffer_size": str(args.capacity),
                "ucie_rxq_high_watermark": str(H),
                "ucie_rxq_low_watermark": str(args.low),
                "ucie_ready_feedback_delay": str(T_fb),
            })
        summary = read_summary(case_dir / "summary_metrics.csv")
        ts_rows = [r for r in read_rows(case_dir / "per_class_timeseries.csv")
                   if safe_int(r.get("class", "-1")) == BE_CLASS]
        max_occ = max((safe_int(r.get("rxq_occupancy", "-1")) for r in ts_rows), default=-1)
        delta = overshoot_bound(args.R_open, T_fb, args.T_pipe, args.G)
        safe_config = int(H + delta <= args.capacity)
        observed_overshoot = int(summary.get("max_overshoot_after_ready_off", -1))
        # Overflow-free if RXQ never reached capacity (within sample period).
        overflow_free = int(0 <= max_occ < args.capacity)
        rows.append({
            "case": label,
            "H": H,
            "L": args.low,
            "feedback_delay": T_fb,
            "capacity": args.capacity,
            "delta_ov_bound": delta,
            "safe_config": safe_config,
            "max_overshoot": observed_overshoot,
            "max_rxq_occupancy": max_occ,
            "overflow_free": overflow_free,
            "bound_holds": int(observed_overshoot <= delta) if observed_overshoot >= 0 else "",
            "overshoot_ratio": (observed_overshoot / delta) if (delta > 0 and observed_overshoot >= 0) else "",
            "trace_dir": str(case_dir),
        })

    write_csv(out_root / "ready_gate_overflow_summary.csv", rows)
    write_svg(out_root / "fig_exp6_overflow_check.svg", rows)
    mismatch = [r for r in rows if r["safe_config"] != r["overflow_free"]]
    print(f"Wrote {out_root / 'ready_gate_overflow_summary.csv'}")
    print(f"Mismatch (safe_config != overflow_free): {len(mismatch)}")
    for r in rows:
        print(f"  {r['case']:<18s} H={r['H']:<3} fb={r['feedback_delay']:<3} "
              f"Δ_ov={r['delta_ov_bound']:<3} safe={r['safe_config']} "
              f"overshoot={r['max_overshoot']:<4} max_occ={r['max_rxq_occupancy']:<4} "
              f"overflow_free={r['overflow_free']}")


if __name__ == "__main__":
    main()

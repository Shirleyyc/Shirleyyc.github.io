#!/usr/bin/env python3
"""EXP8 visualization: model-ablation differential figure.

Reads the summary CSV produced by run_model_ablation.py (one row per mode,
including the per-stage `max_*_delay` columns and `tightness_ratio`) and
renders:
  (i)  a stacked-bar of stage delays per ablation mode;
  (ii) a per-mode bound-violation count and tightness ratio table.

The point of this figure is to visualize that removing a stage changes both
the observed delay decomposition and the bound it should be checked against.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
from pathlib import Path
from typing import Any

STAGES = (
    ("source_noc", "max_source_noc_delay", "#4c78a8"),
    ("packetization", "max_packetization_delay", "#f58518"),
    ("scheduler", "max_scheduler_delay", "#54a24b"),
    ("link_rx_front", "max_link_rx_front_delay", "#72b7b2"),
    ("rxq_release", "max_rxq_release_delay", "#b279a2"),
    ("destination_noc", "max_destination_noc_delay", "#e45756"),
)


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _f(v: object, default: float = 0.0) -> float:
    try:
        x = float(v)  # type: ignore[arg-type]
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _txt(x: float, y: float, t: object, size: int = 12,
         anchor: str = "middle", weight: str = "normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial,sans-serif" '
            f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
            f'{html.escape(str(t))}</text>')


def write_stacked(path: Path, rows: list[dict[str, str]]) -> None:
    if not rows:
        return
    width, height = 920, 520
    x0, x1 = 110, 720
    y0, y1 = 80, 420
    totals = []
    for r in rows:
        totals.append(sum(max(0.0, _f(r.get(col))) for _, col, _ in STAGES))
    bound_max = max(_f(r.get("D_bound")) for r in rows)
    ymax = max([1.0, bound_max] + totals) * 1.18
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 32, "EXP8 Model ablation: stage decomposition vs analytical bound", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
    ]
    n = max(1, len(rows))
    group_w = (x1 - x0) / n
    bar_w = group_w * 0.55
    for i, r in enumerate(rows):
        cx = x0 + group_w * (i + 0.5)
        x = cx - bar_w / 2
        y = y1
        for _, col, color in STAGES:
            v = max(0.0, _f(r.get(col)))
            h = (y1 - y0) * v / ymax
            y -= h
            if h > 0.5:
                parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" '
                             f'width="{bar_w:.1f}" height="{h:.1f}" fill="{color}" stroke="white"/>')
        total = sum(max(0.0, _f(r.get(col))) for _, col, _ in STAGES)
        parts.append(_txt(cx, y - 6, f"sum={total:.0f}", 10))
        bound = _f(r.get("D_bound"))
        if bound > 0:
            yb = y1 - (y1 - y0) * min(bound, ymax) / ymax
            parts.append(f'<line x1="{cx - bar_w/2 - 6}" y1="{yb:.1f}" '
                         f'x2="{cx + bar_w/2 + 6}" y2="{yb:.1f}" '
                         f'stroke="#222" stroke-dasharray="6 3" stroke-width="1.4"/>')
            parts.append(_txt(cx + bar_w/2 + 12, yb + 4, f"D_bound={bound:.0f}", 10, anchor="start"))
        ratio = r.get("tightness_ratio", "")
        viol = r.get("violation_count", "0") or "0"
        parts.append(_txt(cx, y1 + 18, r.get("mode", ""), 11))
        parts.append(_txt(cx, y1 + 32, f"ratio={ratio}", 10))
        parts.append(_txt(cx, y1 + 46, f"viol={viol}", 10,
                          weight="bold" if int(_f(viol)) > 0 else "normal"))
    # legend
    lx = x1 + 18
    parts.append(f'<rect x="{lx - 4}" y="{y0 - 6}" width="170" height="{len(STAGES) * 22 + 16}" '
                 f'fill="white" stroke="#ccc"/>')
    for i, (label, _, color) in enumerate(STAGES):
        yy = y0 + 8 + i * 22
        parts.append(f'<rect x="{lx + 4}" y="{yy}" width="14" height="14" fill="{color}"/>')
        parts.append(_txt(lx + 24, yy + 12, label, 11, anchor="start"))
    parts.append(_txt((x0 + x1) / 2, height - 22, "ablation mode", 12))
    parts.append(_txt(28, (y0 + y1) / 2, "delay (cycles)", 12))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", required=True,
                        help="model_ablation_summary.csv produced by run_model_ablation.py")
    parser.add_argument("--out", default="fig_exp8_ablation.svg")
    args = parser.parse_args()

    rows = read_rows(Path(args.summary))
    rows.sort(key=lambda r: ("link_only", "packetization", "scheduler",
                             "rx_release", "ready_gated", "full").index(r.get("mode", "full"))
              if r.get("mode") in ("link_only", "packetization", "scheduler",
                                   "rx_release", "ready_gated", "full") else 99)
    write_stacked(Path(args.out), rows)
    print(f"Wrote {args.out}")
    for r in rows:
        print(f"  mode={r.get('mode',''):<14s}  D_bound={r.get('D_bound','?'):<6}  "
              f"D_sim_max={r.get('D_sim_max','?'):<6}  ratio={r.get('tightness_ratio','')}  "
              f"viol={r.get('violation_count','0')}")


if __name__ == "__main__":
    main()

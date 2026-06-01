#!/usr/bin/env python3
"""Layer 2 visualization: Pareto frontiers across design-space points.

Reads design_space_summary.csv (from run_design_space_sweep.py) and renders
2-objective scatter plots with the Pareto frontier highlighted, for these
design questions:

  P1 (PHY family A):       latency D_sim vs cost lane_width        (lower-left frontier)
  P2 (interface family B): latency D_sim vs efficiency 1/T_pkt    (down-right frontier;
                            we use 1/T_pkt as a proxy for usable payload throughput)
  P3 (flow family C):      latency D_sim vs RX buffer cost (slack) (lower-left frontier)

Usage:
    python3 plot_pareto.py --summary <csv> --out-dir <dir>
"""

from __future__ import annotations

import argparse
import csv
import html
import math
import re
from pathlib import Path
from typing import Any


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _f(v: object, default: float = float("nan")) -> float:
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


def _line(x1: float, y1: float, x2: float, y2: float,
          color: str = "#222", w: float = 1.0, dash: str = "") -> str:
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" '
            f'x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" '
            f'stroke-width="{w}"{da}/>')


def pareto_lower_left(points: list[tuple[float, float, str]]
                      ) -> list[tuple[float, float, str]]:
    """Frontier where smaller x AND smaller y are better."""
    sorted_pts = sorted(points, key=lambda p: (p[0], p[1]))
    frontier: list[tuple[float, float, str]] = []
    best_y = float("inf")
    for x, y, lbl in sorted_pts:
        if y < best_y:
            frontier.append((x, y, lbl))
            best_y = y
    return frontier


def pareto_down_right(points: list[tuple[float, float, str]]
                      ) -> list[tuple[float, float, str]]:
    """Frontier where larger x AND smaller y are better."""
    sorted_pts = sorted(points, key=lambda p: (-p[0], p[1]))
    frontier: list[tuple[float, float, str]] = []
    best_y = float("inf")
    for x, y, lbl in sorted_pts:
        if y < best_y:
            frontier.append((x, y, lbl))
            best_y = y
    frontier.sort(key=lambda p: p[0])
    return frontier


def render_pareto(out: Path, title: str, x_label: str, y_label: str,
                  points: list[tuple[float, float, str]],
                  frontier: list[tuple[float, float, str]]) -> None:
    width, height = 760, 580
    x0, x1 = 110, 700
    y0, y1 = 90, 480
    if not points:
        out.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="60">'
                       '<text x="20" y="30">no data</text></svg>')
        return
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = 0.0, max(ys) * 1.10 if max(ys) > 0 else 1.0
    if xmax <= xmin:
        xmax = xmin + 1.0
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 36, title, 16, weight="bold"),
        _line(x0, y1, x1, y1, "#222", 1.2),
        _line(x0, y0, x0, y1, "#222", 1.2),
    ]
    def px(x: float) -> float: return x0 + (x1 - x0) * (x - xmin) / (xmax - xmin)
    def py(y: float) -> float: return y1 - (y1 - y0) * (y - ymin) / (ymax - ymin)
    for frac in (0.25, 0.5, 0.75, 1.0):
        y = y1 - (y1 - y0) * frac
        parts.append(_line(x0, y, x1, y, "#eee", 0.8))
        parts.append(_txt(x0 - 8, y + 4, f"{ymax * frac:.0f}", 10, anchor="end"))
        x = x0 + (x1 - x0) * frac
        parts.append(_line(x, y0, x, y1, "#eee", 0.8))
        parts.append(_txt(x, y1 + 16, f"{xmin + (xmax - xmin) * frac:.2f}", 10))
    # frontier polyline
    if len(frontier) >= 2:
        prev = None
        for fx, fy, _ in frontier:
            cx, cy = px(fx), py(fy)
            if prev:
                parts.append(_line(prev[0], prev[1], cx, cy, "#d62728", 2.5))
            prev = (cx, cy)
    on_frontier = {(round(p[0], 6), round(p[1], 6)) for p in frontier}
    for x, y, lbl in points:
        cx, cy = px(x), py(y)
        is_f = (round(x, 6), round(y, 6)) in on_frontier
        color = "#d62728" if is_f else "#1f77b4"
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="{color}" '
                     f'stroke="#333" stroke-width="0.6"/>')
        parts.append(_txt(cx + 7, cy + 4, lbl, 9, anchor="start"))
    parts.append(_txt((x0 + x1) / 2, height - 28, x_label, 12))
    parts.append(_txt(28, (y0 + y1) / 2, y_label, 12))
    parts.append(f'<rect x="{x1 - 192}" y="{y0 + 4}" width="172" height="50" '
                 f'fill="white" stroke="#ccc"/>')
    parts.append(f'<circle cx="{x1 - 178}" cy="{y0 + 22}" r="5" fill="#1f77b4"/>')
    parts.append(_txt(x1 - 168, y0 + 26, "design point", 11, anchor="start"))
    parts.append(f'<circle cx="{x1 - 178}" cy="{y0 + 42}" r="5" fill="#d62728"/>')
    parts.append(_line(x1 - 188, y0 + 42, x1 - 168, y0 + 42, "#d62728", 2.5))
    parts.append(_txt(x1 - 158, y0 + 46, "Pareto frontier", 11, anchor="start"))
    parts.append("</svg>\n")
    out.write_text("\n".join(parts))


def _parse_lane(label: str) -> float:
    m = re.match(r"lane=([\d.]+)", label)
    return float(m.group(1)) if m else float("nan")


def _parse_PF(label: str) -> tuple[float, float]:
    m = re.match(r"P=(\d+),F=(\d+)", label)
    return (float(m.group(1)), float(m.group(2))) if m else (float("nan"), float("nan"))


def _parse_fb_slack(label: str) -> tuple[float, float]:
    m = re.match(r"fb=(\d+),slack=(\d+)", label)
    return (float(m.group(1)), float(m.group(2))) if m else (float("nan"), float("nan"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = _read_rows(Path(args.summary))
    by_fam: dict[str, list[dict[str, str]]] = {}
    for r in rows:
        by_fam.setdefault(r.get("family", "?"), []).append(r)

    # P1: lane vs latency
    if "A_phy" in by_fam:
        pts: list[tuple[float, float, str]] = []
        for r in by_fam["A_phy"]:
            lane = _parse_lane(r.get("label", ""))
            d = _f(r.get("D_sim"))
            if not math.isnan(lane) and d >= 0 and not math.isnan(d):
                pts.append((lane, d, r.get("label", "")))
        front = pareto_lower_left(pts)
        render_pareto(out_dir / "fig_layer2_pareto_phy.svg",
                      "Layer 2 Pareto · PHY: lane cost vs latency",
                      "ucie_lane_width (cost ↑)", "D_sim (cycles)",
                      pts, front)

    # P2: interface — efficiency proxy (1 / T_pkt) vs latency
    if "B_interface" in by_fam:
        pts = []
        for r in by_fam["B_interface"]:
            T_pkt = _f(r.get("T_pkt"))
            d = _f(r.get("D_sim"))
            if T_pkt > 0 and d >= 0:
                pts.append((1.0 / T_pkt, d, r.get("label", "")))
        front = pareto_down_right(pts)
        render_pareto(out_dir / "fig_layer2_pareto_interface.svg",
                      "Layer 2 Pareto · interface: 1/T_pkt vs latency",
                      "1 / T_pkt  (efficiency proxy)", "D_sim (cycles)",
                      pts, front)

    # P3: flow control — slack (RX buffer cost) vs latency
    if "C_flow_control" in by_fam:
        pts = []
        for r in by_fam["C_flow_control"]:
            _, slack = _parse_fb_slack(r.get("label", ""))
            d = _f(r.get("D_sim"))
            if not math.isnan(slack) and d >= 0:
                pts.append((slack, d, r.get("label", "")))
        front = pareto_lower_left(pts)
        render_pareto(out_dir / "fig_layer2_pareto_flow_control.svg",
                      "Layer 2 Pareto · flow control: RX buffer slack vs latency",
                      "watermark slack (UCIe units)", "D_sim (cycles)",
                      pts, front)

    print(f"Wrote Pareto SVGs to {out_dir}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Layer 2 visualization: per-family dominance breakdown.

Reads design_space_summary.csv and renders, for each parameter family, a
two-panel figure:
  (top)    line plot of D_sim and D_bound vs the swept parameter
  (bottom) stacked area of analytical components (T_src, T_pkt, T_sch,
           T_rxfe, T_rel, T_gate, T_dest) vs the same x axis

The stacked area visually reveals which component dominates and where the
dominance switches as the parameter changes.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
from pathlib import Path
from typing import Any

COMPONENTS = (
    ("T_src",   "#4c78a8"),
    ("T_pkt",   "#f58518"),
    ("T_sch",   "#54a24b"),
    ("T_rxfe",  "#72b7b2"),
    ("T_rel",   "#b279a2"),
    ("T_gate",  "#e45756"),
    ("T_dest",  "#9d755d"),
)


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
          color: str, width: float = 2.0, dash: str = "") -> str:
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" '
            f'x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" '
            f'stroke-width="{width}"{da}/>')


def _polygon(points: list[tuple[float, float]], color: str) -> str:
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return f'<polygon points="{pts}" fill="{color}" stroke="white" stroke-width="0.4"/>'


def render_family(family: str, rows: list[dict[str, str]], out: Path) -> None:
    if not rows:
        return
    width, height = 940, 660
    x0, x1 = 110, 820
    top_y0, top_y1 = 80, 320
    bot_y0, bot_y1 = 380, 600

    n = len(rows)
    if n < 2:
        # single point: use index to make rendering meaningful.
        xs = [0.0]
    else:
        xs = [float(i) for i in range(n)]
    xmin, xmax = (min(xs), max(xs)) if xs else (0.0, 1.0)
    if xmax <= xmin:
        xmax = xmin + 1.0

    d_sim = [_f(r.get("D_sim")) for r in rows]
    d_bnd = [_f(r.get("D_bound")) for r in rows]
    finite = [v for v in d_sim + d_bnd if not math.isnan(v) and v >= 0]
    ymax_top = max([1.0] + finite) * 1.18

    comp_values = []
    for r in rows:
        comp_values.append([max(0.0, _f(r.get(name))) for name, _ in COMPONENTS])
    totals = [sum(v) for v in comp_values]
    ymax_bot = max([1.0] + totals) * 1.10

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 32, f"Layer 2  ·  family {family}: D vs analytical decomposition", 16, weight="bold"),
        # top panel axes
        _line(x0, top_y1, x1, top_y1, "#222", 1.2),
        _line(x0, top_y0, x0, top_y1, "#222", 1.2),
        _txt(width / 2, top_y0 - 14, "D_sim (BookSim2) vs D_bound (analytical)", 12, weight="bold"),
        _txt(28, (top_y0 + top_y1) / 2, "delay (cycles)", 12),
        # bottom panel axes
        _line(x0, bot_y1, x1, bot_y1, "#222", 1.2),
        _line(x0, bot_y0, x0, bot_y1, "#222", 1.2),
        _txt(width / 2, bot_y0 - 14, "Analytical D_bound decomposition (stacked)", 12, weight="bold"),
        _txt(28, (bot_y0 + bot_y1) / 2, "stage delay (cycles)", 12),
    ]

    def px(x: float) -> float: return x0 + (x1 - x0) * (x - xmin) / (xmax - xmin)
    def pyt(v: float) -> float: return top_y1 - (top_y1 - top_y0) * v / ymax_top
    def pyb(v: float) -> float: return bot_y1 - (bot_y1 - bot_y0) * v / ymax_bot

    # gridlines (top + bottom)
    for frac in (0.25, 0.5, 0.75, 1.0):
        for (yA, yB, ymax) in ((top_y0, top_y1, ymax_top), (bot_y0, bot_y1, ymax_bot)):
            y = yB - (yB - yA) * frac
            parts.append(_line(x0, y, x1, y, "#eee", 0.8))
            parts.append(_txt(x0 - 8, y + 4, f"{ymax * frac:.0f}", 10, anchor="end"))

    # x ticks (shared)
    for x, r in zip(xs, rows):
        parts.append(_txt(px(x), bot_y1 + 18, str(r.get("label", "")), 10))
        parts.append(_line(px(x), bot_y1, px(x), bot_y1 + 4, "#222", 0.8))
    parts.append(_txt((x0 + x1) / 2, height - 18, "swept parameter", 12))

    # top panel: D_sim & D_bound lines
    for series, color, lbl, dash in (
        (d_sim, "#1f77b4", "D_sim",   ""),
        (d_bnd, "#d95f02", "D_bound", "6 4"),
    ):
        prev = None
        for x, v in zip(xs, series):
            if math.isnan(v) or v < 0:
                continue
            cx, cy = px(x), pyt(v)
            if prev:
                parts.append(_line(prev[0], prev[1], cx, cy, color, 2, dash))
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="{color}"/>')
            prev = (cx, cy)

    # bottom panel: stacked areas
    cumulative = [0.0] * len(rows)
    for ci, (cname, color) in enumerate(COMPONENTS):
        upper_pts: list[tuple[float, float]] = []
        lower_pts: list[tuple[float, float]] = []
        new_cum = []
        for i, x in enumerate(xs):
            v = comp_values[i][ci]
            base = cumulative[i]
            top = base + v
            new_cum.append(top)
            lower_pts.append((px(x), pyb(base)))
            upper_pts.append((px(x), pyb(top)))
        polygon_pts = upper_pts + list(reversed(lower_pts))
        parts.append(_polygon(polygon_pts, color))
        cumulative = new_cum

    # legends
    lx = x1 + 18
    parts.append(f'<rect x="{lx - 4}" y="{top_y0 - 6}" width="100" height="58" fill="white" stroke="#ccc"/>')
    parts.append(_line(lx + 4, top_y0 + 12, lx + 28, top_y0 + 12, "#1f77b4", 2))
    parts.append(_txt(lx + 32, top_y0 + 16, "D_sim", 11, anchor="start"))
    parts.append(_line(lx + 4, top_y0 + 32, lx + 28, top_y0 + 32, "#d95f02", 2, "6 4"))
    parts.append(_txt(lx + 32, top_y0 + 36, "D_bound", 11, anchor="start"))

    parts.append(f'<rect x="{lx - 4}" y="{bot_y0 - 6}" width="100" '
                 f'height="{len(COMPONENTS) * 18 + 14}" fill="white" stroke="#ccc"/>')
    for i, (cname, color) in enumerate(COMPONENTS):
        yy = bot_y0 + 8 + i * 18
        parts.append(f'<rect x="{lx + 4}" y="{yy}" width="14" height="14" fill="{color}"/>')
        parts.append(_txt(lx + 22, yy + 11, cname, 11, anchor="start"))

    parts.append("</svg>\n")
    out.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", required=True,
                        help="design_space_summary.csv from run_design_space_sweep.py")
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = _read_rows(Path(args.summary))
    by_fam: dict[str, list[dict[str, str]]] = {}
    for r in rows:
        by_fam.setdefault(r.get("family", "?"), []).append(r)
    for family, fam_rows in by_fam.items():
        out = out_dir / f"fig_layer2_{family}.svg"
        render_family(family, fam_rows, out)
        print(f"Wrote {out}  ({len(fam_rows)} points)")


if __name__ == "__main__":
    main()

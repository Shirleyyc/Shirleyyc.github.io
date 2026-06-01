#!/usr/bin/env python3
"""EXP7 visualization: D_bound vs observed max delay scatter.

Reads e2e_summary.csv (produced by run_e2e_tightness.py) and renders
a scatter plot with a y=x reference line — the standard "tightness scatter"
for network-calculus papers.
"""

from __future__ import annotations

import argparse
import csv
import html
import math
from pathlib import Path
from typing import Any


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _f(v: object, default: float = float("nan")) -> float:
    try:
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _txt(x: float, y: float, t: object, size: int = 12,
         anchor: str = "middle", weight: str = "normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial,sans-serif" '
            f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'
            f'{html.escape(str(t))}</text>')


def write_scatter(path: Path, rows: list[dict[str, Any]]) -> None:
    width, height = 720, 720
    x0, x1 = 110, 660
    y0, y1 = 90, 640
    pts = []
    for r in rows:
        d = _f(r.get("D_bound"))
        s = _f(r.get("D_sim_max"))
        if math.isnan(d) or math.isnan(s):
            continue
        pts.append((d, s, str(r.get("scenario", ""))))
    if not pts:
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="60">'
                        '<text x="20" y="30">no data</text></svg>')
        return
    vmax = max(max(p[0] for p in pts), max(p[1] for p in pts)) * 1.1
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        _txt(width / 2, 36, "EXP7 E2E tightness: observed max vs analytical bound", 16, weight="bold"),
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="#222" stroke-width="1.2"/>',
        # y = x reference
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y0}" stroke="#888" stroke-dasharray="4 3"/>',
    ]
    def px(v: float) -> float: return x0 + (x1 - x0) * v / vmax
    def py(v: float) -> float: return y1 - (y1 - y0) * v / vmax
    for d, s, name in pts:
        cx, cy = px(d), py(s)
        violated = s > d
        color = "#d62728" if violated else "#1f77b4"
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="{color}" '
                     f'stroke="#333" stroke-width="0.8"/>')
        parts.append(_txt(cx + 9, cy + 4, name, 11, anchor="start"))
    for frac in (0.25, 0.5, 0.75, 1.0):
        v = vmax * frac
        parts.append(f'<line x1="{x0}" y1="{py(v):.1f}" x2="{x1}" y2="{py(v):.1f}" stroke="#eee"/>')
        parts.append(f'<line x1="{px(v):.1f}" y1="{y0}" x2="{px(v):.1f}" y2="{y1}" stroke="#eee"/>')
        parts.append(_txt(x0 - 8, py(v) + 4, f"{v:.0f}", 10, anchor="end"))
        parts.append(_txt(px(v), y1 + 16, f"{v:.0f}", 10))
    parts.append(_txt((x0 + x1) / 2, height - 32, "D_bound (cycles)", 12))
    parts.append(_txt(28, (y0 + y1) / 2, "observed max delay (cycles)", 12))
    parts.append(_txt(x1 - 8, y0 + 14, "y = x", 11, anchor="end"))
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", required=True,
                        help="e2e_summary.csv produced by run_e2e_tightness.py")
    parser.add_argument("--out", default="fig_exp7_tightness_scatter.svg")
    args = parser.parse_args()

    rows = _read_rows(Path(args.summary))
    write_scatter(Path(args.out), rows)
    violations = [r for r in rows if _f(r.get("D_sim_max")) > _f(r.get("D_bound"))]
    print(f"Wrote {args.out}")
    print(f"Scenarios: {len(rows)}  bound violations: {len(violations)}")
    for r in rows:
        d = _f(r.get("D_bound")); s = _f(r.get("D_sim_max"))
        ratio = (s / d) if d > 0 else float("nan")
        print(f"  {r.get('scenario',''):<20s} D_bound={d:<8.1f} obs={s:<8.1f} ratio={ratio:.3f}")


if __name__ == "__main__":
    main()

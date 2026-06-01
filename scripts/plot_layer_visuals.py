#!/usr/bin/env python3
"""Generate paper/meeting SVG figures for Layer1, Layer2, and Layer3.

The script intentionally uses only the Python standard library so the plots can
be regenerated on machines without matplotlib.
"""

from __future__ import annotations

import csv
import html
import math
from pathlib import Path
from typing import Any, Iterable


REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "runs" / "paper_visual_summary"


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def fnum(v: Any, default: float = float("nan")) -> float:
    try:
        x = float(str(v))
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


def svg_text(x: float, y: float, text: object, size: int = 12,
             anchor: str = "middle", weight: str = "normal",
             color: str = "#111") -> str:
    return (
        f"<text x='{x:.1f}' y='{y:.1f}' text-anchor='{anchor}' "
        f"font-family='Arial, sans-serif' font-size='{size}' "
        f"font-weight='{weight}' fill='{color}'>{html.escape(str(text))}</text>"
    )


def svg_line(x1: float, y1: float, x2: float, y2: float,
             color: str = "#111", width: float = 1.0,
             dash: str = "") -> str:
    da = f" stroke-dasharray='{dash}'" if dash else ""
    return (
        f"<line x1='{x1:.1f}' y1='{y1:.1f}' x2='{x2:.1f}' y2='{y2:.1f}' "
        f"stroke='{color}' stroke-width='{width}'{da}/>"
    )


def nice_range(values: Iterable[float], pad: float = 0.08) -> tuple[float, float]:
    vals = [v for v in values if math.isfinite(v)]
    if not vals:
        return 0.0, 1.0
    lo, hi = min(vals), max(vals)
    if lo == hi:
        return 0.0, hi + 1.0
    span = hi - lo
    return max(0.0, lo - span * pad), hi + span * pad


def line_chart(path: Path, title: str, x_label: str, y_label: str,
               series: list[dict[str, Any]], width: int = 760,
               height: int = 440) -> None:
    left, right, top, bottom = 72, 28, 46, 66
    plot_w, plot_h = width - left - right, height - top - bottom
    all_x = [x for s in series for x in s["x"]]
    all_y = [y for s in series for y in s["y"]]
    x_min, x_max = nice_range(all_x, pad=0.02)
    y_min, y_max = nice_range(all_y, pad=0.10)
    if x_max <= x_min:
        x_max = x_min + 1
    if y_max <= y_min:
        y_max = y_min + 1

    def sx(x: float) -> float:
        return left + (x - x_min) / (x_max - x_min) * plot_w

    def sy(y: float) -> float:
        return top + (y_max - y) / (y_max - y_min) * plot_h

    parts = [
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}' viewBox='0 0 {width} {height}'>",
        "<rect width='100%' height='100%' fill='white'/>",
        svg_text(width / 2, 26, title, 17, weight="700"),
        svg_line(left, top + plot_h, left + plot_w, top + plot_h, "#111", 1.2),
        svg_line(left, top, left, top + plot_h, "#111", 1.2),
    ]
    for i in range(6):
        y = y_min + (y_max - y_min) * i / 5
        yy = sy(y)
        parts.append(svg_line(left, yy, left + plot_w, yy, "#e5e7eb", 0.8))
        parts.append(svg_text(left - 8, yy + 4, f"{y:.0f}", 10, anchor="end", color="#333"))
    for i in range(6):
        x = x_min + (x_max - x_min) * i / 5
        xx = sx(x)
        parts.append(svg_text(xx, top + plot_h + 22, f"{x:g}", 10))
    parts.append(svg_text(left + plot_w / 2, height - 20, x_label, 13))
    parts.append(
        f"<text transform='translate(20 {top + plot_h / 2:.1f}) rotate(-90)' "
        f"text-anchor='middle' font-family='Arial, sans-serif' font-size='13'>{html.escape(y_label)}</text>"
    )
    legend_x, legend_y = left + 14, top + 18
    for i, s in enumerate(series):
        y = legend_y + i * 20
        color = s["color"]
        parts.append(svg_line(legend_x, y, legend_x + 25, y, color, 2.5, s.get("dash", "")))
        parts.append(svg_text(legend_x + 34, y + 4, s["label"], 12, anchor="start"))
    for s in series:
        pts = [(x, y) for x, y in zip(s["x"], s["y"]) if math.isfinite(x) and math.isfinite(y)]
        if not pts:
            continue
        color = s["color"]
        dash_attr = f" stroke-dasharray='{s.get('dash')}'" if s.get("dash") else ""
        poly = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in pts)
        parts.append(f"<polyline fill='none' stroke='{color}' stroke-width='2.3'{dash_attr} points='{poly}'/>")
        for x, y in pts:
            parts.append(f"<circle cx='{sx(x):.1f}' cy='{sy(y):.1f}' r='3.5' fill='white' stroke='{color}' stroke-width='1.8'/>")
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def grouped_bar(path: Path, title: str, groups: list[str], values: list[list[float]],
                labels: list[str], colors: list[str], y_label: str) -> None:
    width, height = 720, 420
    left, right, top, bottom = 74, 28, 48, 70
    plot_w, plot_h = width - left - right, height - top - bottom
    ymax = max(max(v) for v in values) * 1.18
    parts = [
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}' viewBox='0 0 {width} {height}'>",
        "<rect width='100%' height='100%' fill='white'/>",
        svg_text(width / 2, 26, title, 17, weight="700"),
        svg_line(left, top + plot_h, left + plot_w, top + plot_h, "#111", 1.2),
        svg_line(left, top, left, top + plot_h, "#111", 1.2),
    ]
    for i in range(6):
        y = ymax * i / 5
        yy = top + plot_h - y / ymax * plot_h
        parts.append(svg_line(left, yy, left + plot_w, yy, "#e5e7eb", 0.8))
        parts.append(svg_text(left - 8, yy + 4, f"{y:.0f}", 10, anchor="end"))
    group_w = plot_w / len(groups)
    bar_w = min(44, group_w / (len(labels) + 1))
    for gi, g in enumerate(groups):
        gx = left + group_w * gi + group_w / 2
        for si, lab in enumerate(labels):
            val = values[si][gi]
            x = gx + (si - (len(labels)-1)/2) * bar_w
            h = val / ymax * plot_h
            parts.append(
                f"<rect x='{x - bar_w/2:.1f}' y='{top + plot_h - h:.1f}' "
                f"width='{bar_w * 0.82:.1f}' height='{h:.1f}' fill='{colors[si]}'/>"
            )
            parts.append(svg_text(x, top + plot_h - h - 6, f"{val:.0f}", 10))
        parts.append(svg_text(gx, top + plot_h + 22, g, 12))
    for i, lab in enumerate(labels):
        lx = left + 12 + i * 150
        parts.append(f"<rect x='{lx:.1f}' y='{top+8+i*0:.1f}' width='14' height='14' fill='{colors[i]}'/>")
        parts.append(svg_text(lx + 22, top + 20, lab, 12, anchor="start"))
    parts.append(
        f"<text transform='translate(20 {top + plot_h / 2:.1f}) rotate(-90)' "
        f"text-anchor='middle' font-family='Arial, sans-serif' font-size='13'>{html.escape(y_label)}</text>"
    )
    parts.append("</svg>\n")
    path.write_text("\n".join(parts))


def layer1() -> None:
    rs = rows(REPO / "runs/layer1_twoclass_BEunp2/l1_twoclass_summary.csv")
    groups = [r["flow"] for r in rs]
    grouped_bar(
        OUT / "fig_layer1_bound_vs_sim.svg",
        "Layer1: End-to-End Bound vs Simulated Max Delay",
        groups,
        [[fnum(r["D_bound"]) for r in rs], [fnum(r["D_sim_max"]) for r in rs]],
        ["Analytical bound", "BookSim max"],
        ["#dc2626", "#2563eb"],
        "Delay (cycles)",
    )


def layer2() -> None:
    root = REPO / "runs/layer2_v2_twoclass_BEunp2"
    r = rows(root / "L2A_lane_summary.csv")
    line_chart(
        OUT / "fig_layer2A_lane_width.svg",
        "Layer2-A: PHY Bandwidth Sweep",
        "ucie_lane_width",
        "Delay (cycles)",
        [
            {"label": "D_bound", "x": [fnum(x["lane"]) for x in r], "y": [fnum(x["D_bound"]) for x in r], "color": "#dc2626"},
            {"label": "D_sim,max", "x": [fnum(x["lane"]) for x in r], "y": [fnum(x["D_sim_max"]) for x in r], "color": "#2563eb"},
        ],
    )
    r = [x for x in rows(root / "L2B_pkt_summary.csv") if x["be_period"] == "200"]
    line_chart(
        OUT / "fig_layer2B_packetization_center.svg",
        "Layer2-B: Packetization Timeout at Center Load",
        "pack_timeout (cycles)",
        "Delay (cycles)",
        [
            {"label": "D_bound", "x": [fnum(x["pack_timeout"]) for x in r], "y": [fnum(x["D_bound"]) for x in r], "color": "#dc2626"},
            {"label": "D_sim,max", "x": [fnum(x["pack_timeout"]) for x in r], "y": [fnum(x["D_sim_max"]) for x in r], "color": "#2563eb"},
            {"label": "util x300", "x": [fnum(x["pack_timeout"]) for x in r], "y": [fnum(x["eta_eff"]) * 300 for x in r], "color": "#16a34a", "dash": "5,4"},
        ],
    )
    r = rows(root / "L2C_release_summary.csv")
    line_chart(
        OUT / "fig_layer2C_rx_release.svg",
        "Layer2-C: RX Release / Reinjection Service",
        "ucie_reinject_rate (NoC flit/cycle)",
        "Delay (cycles)",
        [
            {"label": "D_bound", "x": [fnum(x["reinject_rate"]) for x in r], "y": [fnum(x["D_bound"]) for x in r], "color": "#dc2626"},
            {"label": "D_sim,max", "x": [fnum(x["reinject_rate"]) for x in r], "y": [fnum(x["D_sim_max"]) for x in r], "color": "#2563eb"},
        ],
    )
    r = rows(root / "L2D_priority_summary.csv")
    line_chart(
        OUT / "fig_layer2D_priority_hp_load.svg",
        "Layer2-D: HP Load vs BE Delay",
        "HP offered load",
        "BE delay (cycles)",
        [
            {"label": "D_bound", "x": [fnum(x["rho_f1"]) for x in r], "y": [fnum(x["D_bound"]) for x in r], "color": "#dc2626"},
            {"label": "D_sim,max", "x": [fnum(x["rho_f1"]) for x in r], "y": [fnum(x["D_sim_max"]) for x in r], "color": "#2563eb"},
        ],
    )


def layer3() -> None:
    r = rows(REPO / "runs/layer3_bitcomp_twoclass_final/layer3_stable_aggregate_summary.csv")
    x = [fnum(a["rate"]) for a in r]
    line_chart(
        OUT / "fig_layer3_average_latency.svg",
        "Layer3: Average Packet Latency",
        "Injection rate",
        "Average latency (cycles)",
        [
            {"label": "Monolithic 4x4", "x": x, "y": [fnum(a["monolithic_latency_avg"]) for a in r], "color": "#2563eb"},
            {"label": "4-chiplet", "x": x, "y": [fnum(a["chiplet_latency_avg"]) for a in r], "color": "#dc2626"},
        ],
    )
    line_chart(
        OUT / "fig_layer3_max_latency.svg",
        "Layer3: Maximum Packet Latency",
        "Injection rate",
        "Maximum latency (cycles)",
        [
            {"label": "Monolithic 4x4", "x": x, "y": [fnum(a["monolithic_latency_max"]) for a in r], "color": "#2563eb"},
            {"label": "4-chiplet", "x": x, "y": [fnum(a["chiplet_latency_max"]) for a in r], "color": "#dc2626"},
        ],
    )


def write_summary() -> None:
    files = sorted(p.name for p in OUT.glob("*.svg"))
    (OUT / "VISUAL_SUMMARY.md").write_text(
        "# Layer Visual Summary\n\n"
        "Generated from the current Layer1/Layer2/Layer3 CSV results.\n\n"
        "## Figures\n\n"
        + "\n".join(f"- `{name}`" for name in files)
        + "\n"
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    layer1()
    layer2()
    layer3()
    write_summary()
    print(f"Wrote figures to {OUT}")


if __name__ == "__main__":
    main()
